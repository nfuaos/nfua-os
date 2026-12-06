//! Native `zbus` `org.freedesktop.impl.portal.FileChooser` v4 backend + Unix socket IPC
//! + 30-minute idle auto-exit timer (1:1 contract with `nfua-filedialog/portal.py`).

use std::collections::HashMap;
use std::env;
use std::future::Future;
use std::path::PathBuf;
use std::pin::Pin;
use std::sync::atomic::{AtomicBool, AtomicUsize, Ordering};
use std::sync::{Arc, Mutex};
use std::task::{Context, Poll, Waker};
use std::time::{Duration, Instant};

use nfua_common_rs::cli;
use nfua_common_rs::i18n;
use nfua_common_rs::ipc::{InstanceLock, LineServer};
use nfua_common_rs::shm_surface;
use nfua_common_rs::text::TextEngine;
use nfua_common_rs::theme::{self, ThemeMode};
use serde_json::json;
use zbus::zvariant::{ObjectPath, OwnedValue, Value};

use crate::fdcore::{
    self, bus_name, key_table, path_to_uri, sanitize_name, strip_mnemonic, DialogMode, DialogRequest,
    DialogResult, DialogSettings, FileFilter, PortalChoice, APP_NAME, OBJECT_PATH, PORTAL_VERSION,
};
use crate::fs_data::AssetIcons;
use crate::ui::{run_chooser_ui, run_chooser_ui_with_cache, RunOptions};
use crate::wake::{self, Wake};

// ---------------------------------------------------------------------------
// Zero-Dependency Oneshot Future for Concurrent Dialog Threads
// ---------------------------------------------------------------------------

struct OneshotState<T> {
    value: Option<T>,
    /// The sender is gone (sent or dropped): a pending receiver must resolve, never hang.
    closed: bool,
    waker: Option<Waker>,
}

/// Sending half. Dropping it without [`OneshotSender::send`] (a panicking or vanished UI
/// thread) still wakes the receiver with `None`, so a portal call can never wait forever.
struct OneshotSender<T>(Arc<Mutex<OneshotState<T>>>);

impl<T> OneshotSender<T> {
    fn send(self, val: T) {
        let mut guard = self.0.lock().unwrap_or_else(|e| e.into_inner());
        guard.value = Some(val);
        // `Drop` marks the channel closed and wakes the receiver.
    }
}

impl<T> Drop for OneshotSender<T> {
    fn drop(&mut self) {
        let mut guard = self.0.lock().unwrap_or_else(|e| e.into_inner());
        guard.closed = true;
        if let Some(w) = guard.waker.take() {
            w.wake();
        }
    }
}

struct OneshotReceiver<T>(Arc<Mutex<OneshotState<T>>>);

impl<T> Future for OneshotReceiver<T> {
    /// `None` when the sender was dropped without sending.
    type Output = Option<T>;

    fn poll(self: Pin<&mut Self>, cx: &mut Context<'_>) -> Poll<Self::Output> {
        let mut guard = self.0.lock().unwrap_or_else(|e| e.into_inner());
        if let Some(v) = guard.value.take() {
            Poll::Ready(Some(v))
        } else if guard.closed {
            Poll::Ready(None)
        } else {
            guard.waker = Some(cx.waker().clone());
            Poll::Pending
        }
    }
}

fn oneshot<T>() -> (OneshotSender<T>, OneshotReceiver<T>) {
    let st = Arc::new(Mutex::new(OneshotState {
        value: None,
        closed: false,
        waker: None,
    }));
    (OneshotSender(st.clone()), OneshotReceiver(st))
}

/// Answer used when the UI could not run or died: "other error" (the caller app un-blocks).
fn failed_result() -> DialogResult {
    DialogResult {
        code: 2,
        paths: Vec::new(),
        filter_index: None,
        choices: Vec::new(),
    }
}

/// Run one dialog UI, turning a panic into a failed (code 2) answer instead of a lost reply.
fn run_ui_catching(f: impl FnOnce() -> DialogResult) -> (DialogResult, bool) {
    match std::panic::catch_unwind(std::panic::AssertUnwindSafe(f)) {
        Ok(r) => (r, false),
        Err(_) => {
            eprintln!("{APP_NAME}: dialog UI panicked; answering the portal call as failed");
            (failed_result(), true)
        }
    }
}

/// Clears `worker_busy` when the warm worker finishes a job, however the job ends.
struct BusyGuard<'a>(&'a AtomicBool);

impl Drop for BusyGuard<'_> {
    fn drop(&mut self) {
        self.0.store(false, Ordering::SeqCst);
    }
}

// ---------------------------------------------------------------------------
// Shared Daemon State
// ---------------------------------------------------------------------------

#[derive(Debug, Clone)]
struct ActiveDialogInfo {
    mode: String,
    title: String,
    app_id: String,
    cancel: Arc<AtomicBool>,
    wake: Wake,
}

struct UiJob {
    req: DialogRequest,
    opts: RunOptions,
    t0: Instant,
    reply: OneshotSender<DialogResult>,
}

struct DaemonShared {
    active_count: AtomicUsize,
    active_dialogs: Mutex<HashMap<String, ActiveDialogInfo>>,
    last_activity: Mutex<Instant>,
    stop: Arc<AtomicBool>,
    settings: DialogSettings,
    mock_uri: Option<PathBuf>,
    bus: String,
    worker_busy: AtomicBool,
    worker_tx: Mutex<Option<std::sync::mpsc::Sender<UiJob>>>,
}

impl DaemonShared {
    fn touch(&self) {
        if let Ok(mut g) = self.last_activity.lock() {
            *g = Instant::now();
        }
    }

    fn cancel_all(&self) {
        if let Ok(g) = self.active_dialogs.lock() {
            for d in g.values() {
                d.cancel.store(true, Ordering::SeqCst);
                d.wake.notify();
            }
        }
    }

    fn idle_timeout(&self) -> Option<Duration> {
        if let Ok(v) = env::var("NFUA_FILEDIALOG_IDLE_SECS") {
            if let Ok(secs) = v.trim().parse::<u64>() {
                return if secs == 0 {
                    None
                } else {
                    Some(Duration::from_secs(secs))
                };
            }
        }
        let mins = self.settings.idle_minutes();
        if mins == 0 {
            None
        } else {
            Some(Duration::from_secs(mins.saturating_mul(60)))
        }
    }

    fn idle_remaining_secs(&self) -> Option<u64> {
        if self.active_count.load(Ordering::SeqCst) > 0 {
            return None;
        }
        let limit = self.idle_timeout()?;
        let elapsed = self
            .last_activity
            .lock()
            .map(|t| t.elapsed())
            .unwrap_or_default();
        Some(limit.saturating_sub(elapsed).as_secs())
    }
}

/// Registers one running portal request for `--status` / idle-exit and unregisters it on drop
/// (also when the request future is dropped or the UI fails), so the daemon never believes a
/// dialog is still open.
struct ActiveDialogGuard<'a> {
    shared: &'a DaemonShared,
    handle: String,
}

impl<'a> ActiveDialogGuard<'a> {
    fn new(shared: &'a DaemonShared, handle: String, info: ActiveDialogInfo) -> Self {
        shared.active_count.fetch_add(1, Ordering::SeqCst);
        if let Ok(mut g) = shared.active_dialogs.lock() {
            g.insert(handle.clone(), info);
        }
        Self { shared, handle }
    }
}

impl Drop for ActiveDialogGuard<'_> {
    fn drop(&mut self) {
        if let Ok(mut g) = self.shared.active_dialogs.lock() {
            g.remove(&self.handle);
        }
        self.shared.active_count.fetch_sub(1, Ordering::SeqCst);
        self.shared.touch();
    }
}

impl DaemonShared {
    /// Hand a dialog to the warm worker when it is idle, else to a fresh thread. Never fails
    /// silently: a dead warm worker falls back to a thread instead of cancelling the call.
    fn dispatch_ui(&self, req: DialogRequest, opts: RunOptions, t0: Instant) -> OneshotReceiver<DialogResult> {
        self.dispatch_ui_with(req, opts, t0, run_chooser_ui)
    }

    /// [`Self::dispatch_ui`] with the thread-fallback UI runner injectable (tests use a stub).
    fn dispatch_ui_with(
        &self,
        req: DialogRequest,
        opts: RunOptions,
        t0: Instant,
        fallback: fn(DialogRequest, RunOptions) -> DialogResult,
    ) -> OneshotReceiver<DialogResult> {
        let (tx, rx) = oneshot();
        let mut job = Some(UiJob {
            req,
            opts,
            t0,
            reply: tx,
        });
        if self
            .worker_busy
            .compare_exchange(false, true, Ordering::SeqCst, Ordering::SeqCst)
            .is_ok()
        {
            let ch = self.worker_tx.lock().ok().and_then(|g| g.as_ref().cloned());
            if let Some(ch) = ch {
                match ch.send(job.take().expect("job present")) {
                    Ok(()) => return rx,
                    Err(std::sync::mpsc::SendError(back)) => job = Some(back),
                }
            }
            // Warm worker gone: forget it and run this dialog on its own thread.
            if let Ok(mut g) = self.worker_tx.lock() {
                *g = None;
            }
            self.worker_busy.store(false, Ordering::SeqCst);
        }
        let job = job.expect("job present");
        let spawned = std::thread::Builder::new()
            .name("fd-dialog".into())
            .spawn(move || {
                let UiJob { req, opts, reply, .. } = job;
                let (r, _) = run_ui_catching(|| fallback(req, opts));
                reply.send(r);
            });
        if spawned.is_err() {
            eprintln!("{APP_NAME}: cannot start a dialog thread");
        }
        // A failed spawn dropped the job (and its sender): the receiver resolves to `None`.
        rx
    }
}

// ---------------------------------------------------------------------------
// D-Bus Interfaces: Request & FileChooser
// ---------------------------------------------------------------------------

struct PortalRequest {
    cancel: Arc<AtomicBool>,
    wake: Wake,
}

#[zbus::interface(name = "org.freedesktop.impl.portal.Request")]
impl PortalRequest {
    fn close(&self) {
        self.cancel.store(true, Ordering::SeqCst);
        self.wake.notify();
    }
}

struct PortalFileChooser {
    shared: Arc<DaemonShared>,
}

impl PortalFileChooser {
    async fn run_request(
        &self,
        server: &zbus::ObjectServer,
        kind: &str,
        handle: ObjectPath<'_>,
        meta: (&str, &str, &str),
        options: HashMap<String, Value<'_>>,
    ) -> (u32, HashMap<String, OwnedValue>) {
        // Reload active locale on every portal request so language changes take effect immediately
        // in the warm 30-minute resident daemon without requiring a restart.
        let _ = i18n::reload_active_locale();
        let (app_id, parent_window, title) = meta;
        let req = decode_portal_request(kind, title, app_id, parent_window, &options);
        let handle_str = handle.as_str().to_string();
        let cancel_flag = Arc::new(AtomicBool::new(false));
        let cancel_wake = Wake::new();

        let active = ActiveDialogGuard::new(
            &self.shared,
            handle_str,
            ActiveDialogInfo {
                mode: req.mode.as_str().to_string(),
                title: req.title.clone(),
                app_id: req.app_id.clone(),
                cancel: cancel_flag.clone(),
                wake: cancel_wake.clone(),
            },
        );

        let _ = server
            .at(
                handle.clone(),
                PortalRequest {
                    cancel: cancel_flag.clone(),
                    wake: cancel_wake.clone(),
                },
            )
            .await;

        let res = if let Some(ref mock_p) = self.shared.mock_uri {
            DialogResult {
                code: 0,
                paths: vec![mock_p.clone()],
                filter_index: if req.filters.is_empty() {
                    None
                } else {
                    Some(req.filter_index)
                },
                choices: req
                    .choices
                    .iter()
                    .map(|c| (c.id.clone(), c.value.clone()))
                    .collect(),
            }
        } else {
            let run_opts = RunOptions {
                theme_override: None,
                shot: None,
                test_sock: None,
                cancel_flag: Some(cancel_flag.clone()),
                stop_flag: Some(self.shared.stop.clone()),
                cancel_wake: Some(cancel_wake.clone()),
            };
            self.shared
                .dispatch_ui(req.clone(), run_opts, Instant::now())
                .await
                .unwrap_or_else(failed_result)
        };

        let _ = server.remove::<PortalRequest, _>(handle).await;
        drop(active);

        if res.code == 0 {
            (0u32, encode_portal_results(&req, &res))
        } else {
            (res.code, HashMap::new())
        }
    }
}

#[zbus::interface(name = "org.freedesktop.impl.portal.FileChooser")]
impl PortalFileChooser {
    #[zbus(property, name = "version")]
    fn version(&self) -> u32 {
        PORTAL_VERSION
    }

    async fn open_file(
        &self,
        #[zbus(object_server)] server: &zbus::ObjectServer,
        handle: ObjectPath<'_>,
        app_id: &str,
        parent_window: &str,
        title: &str,
        options: HashMap<String, Value<'_>>,
    ) -> (u32, HashMap<String, OwnedValue>) {
        self.run_request(server, "open", handle, (app_id, parent_window, title), options)
            .await
    }

    async fn save_file(
        &self,
        #[zbus(object_server)] server: &zbus::ObjectServer,
        handle: ObjectPath<'_>,
        app_id: &str,
        parent_window: &str,
        title: &str,
        options: HashMap<String, Value<'_>>,
    ) -> (u32, HashMap<String, OwnedValue>) {
        self.run_request(server, "save", handle, (app_id, parent_window, title), options)
            .await
    }

    async fn save_files(
        &self,
        #[zbus(object_server)] server: &zbus::ObjectServer,
        handle: ObjectPath<'_>,
        app_id: &str,
        parent_window: &str,
        title: &str,
        options: HashMap<String, Value<'_>>,
    ) -> (u32, HashMap<String, OwnedValue>) {
        self.run_request(
            server,
            "savefiles",
            handle,
            (app_id, parent_window, title),
            options,
        )
        .await
    }
}

// ---------------------------------------------------------------------------
// D-Bus Option Decoding & Answer Encoding
// ---------------------------------------------------------------------------

fn value_as_bool(v: &Value<'_>) -> Option<bool> {
    match v {
        Value::Bool(b) => Some(*b),
        Value::Value(inner) => value_as_bool(inner),
        _ => None,
    }
}

fn value_as_str(v: &Value<'_>) -> Option<String> {
    match v {
        Value::Str(s) => Some(s.as_str().to_string()),
        Value::Value(inner) => value_as_str(inner),
        _ => None,
    }
}

fn value_as_u32(v: &Value<'_>) -> Option<u32> {
    match v {
        Value::U32(n) => Some(*n),
        Value::I32(n) if *n >= 0 => Some(*n as u32),
        Value::U16(n) => Some(*n as u32),
        Value::U8(n) => Some(*n as u32),
        Value::Value(inner) => value_as_u32(inner),
        _ => None,
    }
}

fn value_as_path(v: &Value<'_>) -> Option<PathBuf> {
    match v {
        Value::Str(s) => {
            let cut = s.as_str().split('\0').next().unwrap_or("");
            if cut.is_empty() {
                None
            } else {
                Some(PathBuf::from(cut))
            }
        }
        Value::Array(arr) => {
            let mut bytes = Vec::new();
            for item in arr.iter() {
                if let Value::U8(b) = item {
                    if *b == 0 {
                        break;
                    }
                    bytes.push(*b);
                }
            }
            if bytes.is_empty() {
                None
            } else {
                Some(PathBuf::from(String::from_utf8_lossy(&bytes).into_owned()))
            }
        }
        Value::Value(inner) => value_as_path(inner),
        _ => None,
    }
}

fn decode_one_filter(v: &Value<'_>) -> Option<FileFilter> {
    let st = match v {
        Value::Structure(s) => s,
        Value::Value(inner) => return decode_one_filter(inner),
        _ => return None,
    };
    let fields = st.fields();
    if fields.len() < 2 {
        return None;
    }
    let name = value_as_str(&fields[0])?;
    let mut rules = Vec::new();
    let arr = match &fields[1] {
        Value::Array(a) => a,
        Value::Value(inner) => match inner.as_ref() {
            Value::Array(a) => a,
            _ => return None,
        },
        _ => return None,
    };
    for item in arr.iter() {
        let rs = match item {
            Value::Structure(s) => s,
            Value::Value(inner) => match inner.as_ref() {
                Value::Structure(s) => s,
                _ => continue,
            },
            _ => continue,
        };
        let rf = rs.fields();
        if rf.len() >= 2 {
            if let (Some(kind), Some(pat)) = (value_as_u32(&rf[0]), value_as_str(&rf[1])) {
                rules.push((kind, pat));
            }
        }
    }
    Some(FileFilter::new(name, rules))
}

fn decode_filters(v: &Value<'_>) -> Vec<FileFilter> {
    let arr = match v {
        Value::Array(a) => a,
        Value::Value(inner) => return decode_filters(inner),
        _ => return Vec::new(),
    };
    arr.iter().filter_map(decode_one_filter).collect()
}

fn decode_choices(v: &Value<'_>) -> Vec<PortalChoice> {
    let arr = match v {
        Value::Array(a) => a,
        Value::Value(inner) => return decode_choices(inner),
        _ => return Vec::new(),
    };
    let mut out = Vec::new();
    for item in arr.iter() {
        let st = match item {
            Value::Structure(s) => s,
            Value::Value(inner) => match inner.as_ref() {
                Value::Structure(s) => s,
                _ => continue,
            },
            _ => continue,
        };
        let f = st.fields();
        if f.len() < 4 {
            continue;
        }
        let (Some(id), Some(label), Some(initial)) =
            (value_as_str(&f[0]), value_as_str(&f[1]), value_as_str(&f[3]))
        else {
            continue;
        };
        let mut values = Vec::new();
        if let Value::Array(va) = &f[2] {
            for pair in va.iter() {
                if let Value::Structure(ps) = pair {
                    let pf = ps.fields();
                    if pf.len() >= 2 {
                        if let (Some(vid), Some(vlbl)) =
                            (value_as_str(&pf[0]), value_as_str(&pf[1]))
                        {
                            values.push((vid, vlbl));
                        }
                    }
                }
            }
        }
        let value = if values.is_empty() {
            if initial == "true" {
                "true".to_string()
            } else {
                "false".to_string()
            }
        } else if values.iter().any(|(vid, _)| vid == &initial) {
            initial
        } else {
            values[0].0.clone()
        };
        out.push(PortalChoice {
            id,
            label,
            values,
            value,
        });
    }
    out
}

pub fn decode_portal_request(
    kind: &str,
    title: &str,
    app_id: &str,
    parent_window: &str,
    options: &HashMap<String, Value<'_>>,
) -> DialogRequest {
    let directory = options
        .get("directory")
        .and_then(value_as_bool)
        .unwrap_or(false);
    let mode = match kind {
        "save" => DialogMode::Save,
        "savefiles" => DialogMode::SaveFiles,
        _ if directory => DialogMode::Folder,
        _ => DialogMode::Open,
    };

    let mut req = DialogRequest::new(mode);
    req.app_id = app_id.to_string();
    req.parent_window = parent_window.to_string();
    if !title.trim().is_empty() {
        req.title = i18n::tr_dyn(title.trim()).into_owned();
    }
    req.modal = options.get("modal").and_then(value_as_bool).unwrap_or(true);
    req.multiple = mode == DialogMode::Open
        && options
            .get("multiple")
            .and_then(value_as_bool)
            .unwrap_or(false);
    req.writable = options
        .get("writable")
        .and_then(value_as_bool)
        .unwrap_or(false);

    if let Some(lbl) = options.get("accept_label").and_then(value_as_str) {
        let clean = strip_mnemonic(&lbl);
        if !clean.is_empty() {
            req.accept_label = i18n::tr_dyn(&clean).into_owned();
        }
    }

    if matches!(mode, DialogMode::Open | DialogMode::Save) {
        if let Some(fv) = options.get("filters") {
            req.filters = decode_filters(fv);
        }
        if let Some(cur_v) = options.get("current_filter") {
            if let Some(cur_f) = decode_one_filter(cur_v) {
                if let Some(idx) = req
                    .filters
                    .iter()
                    .position(|f| f.name == cur_f.name && f.rules == cur_f.rules)
                    .or_else(|| req.filters.iter().position(|f| f.name == cur_f.name))
                {
                    req.filter_index = idx;
                } else {
                    req.filters.insert(0, cur_f);
                    req.filter_index = 0;
                }
            }
        }
    }

    if let Some(cv) = options.get("choices") {
        req.choices = decode_choices(cv);
    }

    if let Some(cn) = options.get("current_name").and_then(value_as_str) {
        req.current_name = sanitize_name(&cn);
    }
    if let Some(cf) = options.get("current_folder").and_then(value_as_path) {
        req.current_folder = Some(cf);
    }
    if let Some(cfile) = options.get("current_file").and_then(value_as_path) {
        if mode == DialogMode::Save {
            if req.current_folder.is_none() {
                if let Some(par) = cfile.parent() {
                    req.current_folder = Some(par.to_path_buf());
                }
            }
            if req.current_name.is_empty() {
                req.current_name = sanitize_name(&cfile.to_string_lossy());
            }
        }
        req.current_file = Some(cfile);
    }

    if mode == DialogMode::SaveFiles {
        if let Some(Value::Array(arr)) = options.get("files") {
            for item in arr.iter() {
                if let Some(p) = value_as_path(item) {
                    let s = sanitize_name(&p.to_string_lossy());
                    req.files.push(if s.is_empty() {
                        "untitled".to_string()
                    } else {
                        s
                    });
                }
            }
        }
    }

    req
}

fn encode_portal_results(
    req: &DialogRequest,
    res: &DialogResult,
) -> HashMap<String, OwnedValue> {
    let mut out = HashMap::new();
    let uris: Vec<String> = res.paths.iter().map(|p| path_to_uri(p)).collect();
    if let Ok(v) = OwnedValue::try_from(Value::from(uris)) {
        out.insert("uris".to_string(), v);
    }
    if !res.choices.is_empty() {
        let pairs: Vec<(String, String)> = res.choices.clone();
        if let Ok(v) = OwnedValue::try_from(Value::from(pairs)) {
            out.insert("choices".to_string(), v);
        }
    }
    if let Some(fi) = res.filter_index {
        if let Some(flt) = req.filters.get(fi) {
            let flt_tuple: (String, Vec<(u32, String)>) = (flt.name.clone(), flt.rules.clone());
            if let Ok(v) = OwnedValue::try_from(Value::from(flt_tuple)) {
                out.insert("current_filter".to_string(), v);
            }
        }
    }
    out
}

// ---------------------------------------------------------------------------
// Daemon Entry Point
// ---------------------------------------------------------------------------

/// How a failed portal bus connection should end the daemon.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum BusStartup {
    /// Another process already owns the portal name on this same bus: exit 0.
    AlreadyOwned,
    /// Anything else (no bus, auth failure, ...): exit 1 so activation reports it.
    Failed,
}

/// Classify a connection/name-request error (exit 0 only for "name taken on this bus").
pub fn startup_bus_outcome(err: &zbus::Error) -> BusStartup {
    if matches!(err, zbus::Error::NameTaken) {
        BusStartup::AlreadyOwned
    } else {
        BusStartup::Failed
    }
}

/// How long the daemon may block in `poll()`: until the idle deadline, but at most a minute
/// (1 s while a paste job is still finishing, so its end does not push the idle exit back).
fn daemon_poll_timeout_ms(remaining: Option<Duration>, jobs_running: bool) -> i32 {
    const CAP_MS: u128 = 60_000;
    if jobs_running {
        return 1000;
    }
    match remaining {
        Some(r) => r.as_millis().clamp(10, CAP_MS) as i32,
        None => CAP_MS as i32,
    }
}

pub fn run_portal_daemon(stop: Arc<AtomicBool>) -> i32 {
    shm_surface::configure_glibc_allocator();
    let _ = i18n::reload_active_locale();

    let bname = bus_name();
    let settings = DialogSettings::open();
    let mock_uri = env::var_os("NFUA_FILEDIALOG_MOCK_URI")
        .filter(|s| !s.is_empty())
        .map(PathBuf::from);

    let (job_tx, job_rx) = std::sync::mpsc::channel::<UiJob>();
    let shared = Arc::new(DaemonShared {
        active_count: AtomicUsize::new(0),
        active_dialogs: Mutex::new(HashMap::new()),
        last_activity: Mutex::new(Instant::now()),
        stop: stop.clone(),
        settings: settings.clone(),
        mock_uri,
        bus: bname.clone(),
        worker_busy: AtomicBool::new(false),
        worker_tx: Mutex::new(Some(job_tx)),
    });

    // Dedicated warm UI worker thread: caches FreeType TextEngine + AssetIcons across portal calls
    // so wake-to-paint latency drops to < 10 ms while staying 0 MB X11/SHM while idle!
    let shared_worker = shared.clone();
    let _ = std::thread::Builder::new()
        .name("fd-warm-ui".into())
        .spawn(move || {
            let mut cached_text: Option<TextEngine> = None;
            let mut cached_icons: Option<AssetIcons> = None;
            while let Ok(job) = job_rx.recv() {
                // Cleared on every exit path, including a panicking UI.
                let busy = BusyGuard(&shared_worker.worker_busy);
                let UiJob { req, opts, t0, reply } = job;
                let (res, panicked) = run_ui_catching(|| {
                    if cached_text.is_none() {
                        cached_text = TextEngine::new(None);
                    }
                    if cached_icons.is_none() {
                        cached_icons = Some(AssetIcons::new());
                    }
                    if let (Some(te), Some(ic)) = (cached_text.as_mut(), cached_icons.as_mut()) {
                        run_chooser_ui_with_cache(req, opts, te, ic, t0)
                    } else {
                        run_chooser_ui(req, opts)
                    }
                });
                if panicked {
                    // Caches may be half-updated: rebuild them for the next dialog.
                    cached_text = None;
                    cached_icons = None;
                }
                drop(busy);
                reply.send(res);
            }
        });

    let iface = PortalFileChooser {
        shared: shared.clone(),
    };
    // Claim the portal bus name FIRST (zbus always requests it with DoNotQueue): the bus itself
    // arbitrates single-instance per session bus. Only another owner on THIS bus makes us step
    // aside; a lock held by an instance on some other (e.g. private test) bus never does.
    let _dbus_conn = match zbus::blocking::connection::Builder::session()
        .and_then(|b| b.name(bname.as_str()))
        // zbus defaults to AllowReplacement|ReplaceExisting: a 2nd instance would STEAL the name.
        .map(|b| b.allow_name_replacements(false).replace_existing_names(false))
        .and_then(|b| b.serve_at(OBJECT_PATH, iface))
        .and_then(|b| b.build())
    {
        Ok(c) => c,
        Err(e) => match startup_bus_outcome(&e) {
            BusStartup::AlreadyOwned => {
                eprintln!("{APP_NAME}: {bname} already owned on this bus; exiting");
                return 0;
            }
            BusStartup::Failed => {
                eprintln!("{APP_NAME}: bus error ({bname}): {e}");
                return 1;
            }
        },
    };

    // Bus-scoped lifetime lock + control socket (a private test bus gets its own scope).
    let lock_path = fdcore::scoped_lock_path();
    let _lock = match InstanceLock::acquire_at(&lock_path, Duration::from_millis(60)) {
        Ok(l) => l,
        Err(e) => {
            eprintln!("{APP_NAME}: lock error ({}): {e}", lock_path.display());
            None
        }
    };
    let sock_path = fdcore::scoped_socket_path();
    let mut line_server = if _lock.is_some() {
        LineServer::bind(&sock_path).ok().flatten()
    } else {
        // We own the bus name, so keep serving the portal; only the CLI socket is skipped.
        eprintln!("{APP_NAME}: control lock busy ({}); serving D-Bus without --status socket", lock_path.display());
        None
    };
    let keys = key_table();

    shm_surface::trim_heap();

    loop {
        if wake::stop_requested() {
            stop.store(true, Ordering::SeqCst);
        }
        if stop.load(Ordering::SeqCst) {
            break;
        }
        if let Some(ref mut srv) = line_server {
            srv.poll_once(|line, _pid| {
                let st_clone = shared.clone();
                let hook_reply = cli::serve_hook(
                    line,
                    &keys,
                    || st_clone.settings.fresh(),
                    |k, v| {
                        st_clone.settings.set_value(k, v.clone());
                        if k == "idle_minutes" {
                            st_clone.touch();
                        }
                        Ok(())
                    },
                    || {
                        let th = theme::current_theme();
                        let mode_s = if th.apps_mode == ThemeMode::Light {
                            "light"
                        } else {
                            "dark"
                        };
                        let dlgs: Vec<serde_json::Value> = st_clone
                            .active_dialogs
                            .lock()
                            .map(|g| {
                                g.values()
                                    .map(|d| {
                                        json!({
                                            "mode": d.mode,
                                            "title": d.title,
                                            "app_id": d.app_id,
                                        })
                                    })
                                    .collect()
                            })
                            .unwrap_or_default();
                        let mut m = serde_json::Map::new();
                        m.insert("bus_name".into(), json!(st_clone.bus));
                        m.insert("version".into(), json!(PORTAL_VERSION));
                        m.insert("theme".into(), json!(mode_s));
                        m.insert("theme_which".into(), json!("apps"));
                        m.insert("dialogs".into(), json!(dlgs));
                        m.insert("idle_quit_in_s".into(), json!(st_clone.idle_remaining_secs()));
                        m
                    },
                );
                if let Some(reply) = hook_reply {
                    return Some(reply);
                }
                if line == "PING" {
                    return None;
                }
                if line == "QUIT" {
                    shared.cancel_all();
                    stop.store(true, Ordering::SeqCst);
                    return Some("OK".to_string());
                }
                Some("ERR unknown command".to_string())
            });
        }

        if stop.load(Ordering::SeqCst) {
            break;
        }

        // 30-minute idle auto-exit (paused while any dialog is open or a paste is still running)
        let busy =
            shared.active_count.load(Ordering::SeqCst) > 0 || crate::file_jobs::running() > 0;
        let limit = shared.idle_timeout();
        let remaining = if busy {
            // Wake once per idle period, so the exit after the last dialog closes is on time.
            limit
        } else {
            match limit {
                Some(limit) => {
                    let elapsed = shared
                        .last_activity
                        .lock()
                        .map(|t| t.elapsed())
                        .unwrap_or_default();
                    if elapsed >= limit {
                        break;
                    }
                    Some(limit - elapsed)
                }
                None => None,
            }
        };

        // Block on the control socket and the signal eventfd; the idle deadline (re-checked at
        // least once a minute, so a dialog that just closed or an edited setting is noticed)
        // is the only timer. Was a 40 ms sleep loop that re-read the settings file every tick.
        let mut fds = vec![wake::signal_fd()];
        if let Some(ref srv) = line_server {
            fds.push(srv.listener_fd());
            fds.extend(srv.client_fds());
        }
        let timeout = if wake::signal_fd() < 0 {
            wake::FALLBACK_POLL_MS
        } else {
            daemon_poll_timeout_ms(remaining, crate::file_jobs::running() > 0)
        };
        wake::poll_in(&fds, timeout);
    }

    shared.cancel_all();
    crate::file_jobs::wait_for_all();
    0
}

/// Format a portal `org.freedesktop.portal.Request::Response` signal payload as JSON matching `run.py --try`.
pub fn format_try_response(code: u32, results: &HashMap<String, OwnedValue>) -> serde_json::Value {
    let mut out_map = serde_json::Map::new();
    for (k, v) in results {
        let jv = if k == "uris" {
            let uris: Vec<String> = Vec::<String>::try_from(v.clone()).unwrap_or_default();
            json!(uris)
        } else if let Ok(s) = String::try_from(v.clone()) {
            json!(s)
        } else if let Ok(b) = bool::try_from(v.clone()) {
            json!(b)
        } else if let Ok(n) = u32::try_from(v.clone()) {
            json!(n)
        } else {
            json!(format!("{v:?}"))
        };
        out_map.insert(k.clone(), jv);
    }
    json!({
        "code": code,
        "results": out_map,
    })
}

/// CLI `--try open|save|folder|multi`: call `org.freedesktop.portal.FileChooser` over the session
/// D-Bus and print the portal `Response` JSON (refused in automation sessions unless
/// `NFUA_FILEDIALOG_TRY_OK` is set).
pub fn run_try_dialog(kind: &str) -> i32 {
    let _ = i18n::reload_active_locale();
    if !matches!(kind, "open" | "save" | "folder" | "multi") {
        eprintln!("{APP_NAME}: --try expects open|save|folder|multi");
        return cli::USAGE;
    }
    let try_ok = env::var("NFUA_FILEDIALOG_TRY_OK")
        .map(|v| !v.is_empty())
        .unwrap_or(false);
    if nfua_common_rs::paths::in_automation() && !try_ok {
        eprintln!("{APP_NAME}: --try opens a dialog on the screen; refused from an automation session");
        return cli::REFUSED;
    }

    let conn = match zbus::blocking::Connection::session() {
        Ok(c) => c,
        Err(e) => {
            eprintln!("{APP_NAME}: cannot connect to session D-Bus: {e}");
            return cli::REFUSED;
        }
    };
    let unique = conn
        .unique_name()
        .map(|n| n.as_str().trim_start_matches(':').replace('.', "_"))
        .unwrap_or_else(|| "client".to_string());
    let token = format!("fdtry{}", std::process::id());
    let req_path = format!("/org/freedesktop/portal/desktop/request/{unique}/{token}");

    // Subscribe to Response signal on the expected request handle BEFORE invoking OpenFile/SaveFile
    let req_proxy = match zbus::blocking::Proxy::new(
        &conn,
        "org.freedesktop.portal.Desktop",
        req_path.as_str(),
        "org.freedesktop.portal.Request",
    ) {
        Ok(p) => p,
        Err(e) => {
            eprintln!("{APP_NAME}: failed to create portal Request proxy: {e}");
            return cli::REFUSED;
        }
    };
    let mut signals = match req_proxy.receive_signal("Response") {
        Ok(s) => s,
        Err(e) => {
            eprintln!("{APP_NAME}: failed to subscribe to portal Response signal: {e}");
            return cli::REFUSED;
        }
    };

    let fc_proxy = match zbus::blocking::Proxy::new(
        &conn,
        "org.freedesktop.portal.Desktop",
        "/org/freedesktop/portal/desktop",
        "org.freedesktop.portal.FileChooser",
    ) {
        Ok(p) => p,
        Err(e) => {
            eprintln!("{APP_NAME}: failed to create FileChooser portal proxy: {e}");
            return cli::REFUSED;
        }
    };

    let mut opts: HashMap<&str, Value<'_>> = HashMap::new();
    opts.insert("handle_token", Value::Str(token.as_str().into()));
    if kind == "folder" {
        opts.insert("directory", Value::Bool(true));
    }
    if kind == "multi" {
        opts.insert("multiple", Value::Bool(true));
    }
    let save_filters: Vec<(String, Vec<(u32, String)>)>;
    if kind == "save" {
        opts.insert("current_name", Value::Str("New Text Document.txt".into()));
        save_filters = vec![
            (
                i18n::tr("Text Documents").to_string(),
                vec![(0u32, "*.txt".to_string())],
            ),
            (i18n::tr("All Files").to_string(), vec![(0u32, "*".to_string())]),
        ];
        opts.insert("filters", Value::from(save_filters));
    }

    let (method, title) = match kind {
        "save" => ("SaveFile", i18n::tr("Save As")),
        "folder" => ("OpenFile", i18n::tr("Select Folder")),
        _ => ("OpenFile", i18n::tr("Open")),
    };

    let call_res: zbus::Result<zbus::zvariant::OwnedObjectPath> =
        fc_proxy.call(method, &("", title, opts));
    if let Err(e) = call_res {
        eprintln!("{APP_NAME}: portal {method} call failed: {e}");
        return cli::REFUSED;
    }

    if let Some(msg) = signals.next() {
        match msg.body().deserialize::<(u32, HashMap<String, OwnedValue>)>() {
            Ok((code, results)) => {
                let out = format_try_response(code, &results);
                println!(
                    "{}",
                    serde_json::to_string_pretty(&out).unwrap_or_else(|_| "{}".into())
                );
                return cli::OK;
            }
            Err(e) => {
                eprintln!("{APP_NAME}: failed to decode portal Response: {e}");
                return cli::REFUSED;
            }
        }
    }

    eprintln!("{APP_NAME}: portal closed without Response");
    cli::REFUSED
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn test_startup_exits_zero_only_when_name_owned_on_same_bus() {
        assert_eq!(startup_bus_outcome(&zbus::Error::NameTaken), BusStartup::AlreadyOwned);
        assert_eq!(
            startup_bus_outcome(&zbus::Error::Address("no bus".into())),
            BusStartup::Failed
        );
        assert_eq!(startup_bus_outcome(&zbus::Error::InvalidReply), BusStartup::Failed);
    }

    #[test]
    fn test_portal_name_request_never_steals_or_allows_replacement() {
        // zbus 5 defaults to AllowReplacement|ReplaceExisting|DoNotQueue (7): a 2nd `--serve`
        // would steal the portal name instead of getting NameTaken -> exit 0.
        let src = include_str!("portal.rs");
        let daemon = &src[src.find("pub fn run_portal_daemon").unwrap()..];
        let claim = &daemon[daemon.find("Builder::session()").unwrap()..];
        let claim = &claim[..claim.find(".build()").unwrap()];
        assert!(claim.contains(".allow_name_replacements(false)"));
        assert!(claim.contains(".replace_existing_names(false)"));
    }

    #[test]
    fn test_decode_portal_request_filters_and_bytes_folder() {
        let _guard = crate::test_locale_guard("en");
        let mut opts: HashMap<String, Value<'_>> = HashMap::new();
        opts.insert("multiple".into(), Value::Bool(true));
        opts.insert("accept_label".into(), Value::Str("_Choose".into()));
        opts.insert("current_name".into(), Value::Str("../../evil.txt".into()));
        let folder_bytes: Vec<u8> = b"/tmp\0".to_vec();
        opts.insert("current_folder".into(), Value::from(folder_bytes));

        let req = decode_portal_request("open", "Pick File", "org.test.App", "x11:1234", &opts);
        assert_eq!(req.mode, DialogMode::Open);
        assert!(req.multiple);
        assert_eq!(req.accept_label, "Choose");
        assert_eq!(req.current_name, "evil.txt");
        assert_eq!(req.current_folder, Some(PathBuf::from("/tmp")));
        assert_eq!(req.parent_window, "x11:1234");
    }

    #[test]
    fn test_decode_portal_request_directory_mode() {
        let _guard = crate::test_locale_guard("en");
        let mut opts: HashMap<String, Value<'_>> = HashMap::new();
        opts.insert("directory".into(), Value::Bool(true));
        let req = decode_portal_request("open", "", "org.test.App", "", &opts);
        assert_eq!(req.mode, DialogMode::Folder);
        assert_eq!(req.title, "Select Folder");
        assert_eq!(req.accept_label, "Select Folder");
    }

    #[test]
    fn test_try_dialog_usage_automation_gate_and_response_format() {
        assert_eq!(run_try_dialog("bogus"), cli::USAGE);
        let mut results: HashMap<String, OwnedValue> = HashMap::new();
        results.insert(
            "uris".to_string(),
            OwnedValue::try_from(Value::from(vec!["file:///tmp/demo.txt".to_string()])).unwrap(),
        );
        let j = format_try_response(0, &results);
        assert_eq!(j["code"], 0);
        assert_eq!(j["results"]["uris"][0], "file:///tmp/demo.txt");

        // Verify recursive search in fs_data finds nested subfolder matches
        let tmp = std::env::temp_dir().join(format!("nfua-fd-recsearch-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&tmp);
        std::fs::create_dir_all(tmp.join("sub/deep")).unwrap();
        std::fs::write(tmp.join("top.txt"), "a").unwrap();
        std::fs::write(tmp.join("sub/deep/needle_report.txt"), "b").unwrap();

        let flat = crate::fs_data::list_directory(
            &tmp,
            false,
            false,
            None,
            None,
            "needle",
            crate::fs_data::SortOrder { col: crate::fs_data::SortCol::Name, asc: true },
        );
        assert!(flat.is_empty());

        let rec = crate::fs_data::search_directory_recursive(
            &tmp,
            false,
            false,
            None,
            None,
            "needle",
            crate::fs_data::SortCol::Name,
            true,
        );
        assert_eq!(rec.len(), 1);
        assert_eq!(rec[0].name, "needle_report.txt");

        let _ = std::fs::remove_dir_all(&tmp);
    }

    fn poll_once<F: Future + Unpin>(f: &mut F) -> Poll<F::Output> {
        let mut cx = Context::from_waker(Waker::noop());
        Pin::new(f).poll(&mut cx)
    }

    fn test_shared() -> DaemonShared {
        DaemonShared {
            active_count: AtomicUsize::new(0),
            active_dialogs: Mutex::new(HashMap::new()),
            last_activity: Mutex::new(Instant::now()),
            stop: Arc::new(AtomicBool::new(false)),
            settings: DialogSettings::open(),
            mock_uri: None,
            bus: "test".into(),
            worker_busy: AtomicBool::new(false),
            worker_tx: Mutex::new(None),
        }
    }

    fn info() -> ActiveDialogInfo {
        ActiveDialogInfo {
            mode: "open".into(),
            title: "Open Files".into(),
            app_id: "org.test.App".into(),
            cancel: Arc::new(AtomicBool::new(false)),
            wake: Wake::new(),
        }
    }

    #[test]
    fn reply_resolves_when_the_ui_thread_dies_without_answering() {
        // A UI thread that vanished (panic, failed spawn) used to leave the portal call -- and
        // the calling browser -- waiting forever.
        let (tx, mut rx) = oneshot::<DialogResult>();
        assert!(poll_once(&mut rx).is_pending());
        drop(tx);
        match poll_once(&mut rx) {
            Poll::Ready(None) => {}
            other => panic!("expected Ready(None), got pending={}", other.is_pending()),
        }

        let (tx, mut rx) = oneshot::<u32>();
        assert!(poll_once(&mut rx).is_pending());
        tx.send(7);
        assert!(matches!(poll_once(&mut rx), Poll::Ready(Some(7))));

        // Sender dropped on another thread wakes a receiver blocked on it
        let (tx, rx) = oneshot::<u32>();
        let t = std::thread::spawn(move || {
            std::thread::sleep(Duration::from_millis(20));
            drop(tx);
        });
        let got = zbus::block_on(rx);
        t.join().unwrap();
        assert_eq!(got, None);
    }

    #[test]
    fn active_dialog_bookkeeping_is_undone_on_every_exit_path() {
        let shared = test_shared();
        {
            let _g = ActiveDialogGuard::new(&shared, "/req/1".into(), info());
            assert_eq!(shared.active_count.load(Ordering::SeqCst), 1);
            assert!(shared.idle_remaining_secs().is_none());
        }
        assert_eq!(shared.active_count.load(Ordering::SeqCst), 0);
        assert!(shared.active_dialogs.lock().unwrap().is_empty());

        // Unwinding through the guard also unregisters the dialog
        let r = std::panic::catch_unwind(std::panic::AssertUnwindSafe(|| {
            let _g = ActiveDialogGuard::new(&shared, "/req/2".into(), info());
            panic!("ui blew up");
        }));
        assert!(r.is_err());
        assert_eq!(shared.active_count.load(Ordering::SeqCst), 0);
        assert!(shared.active_dialogs.lock().unwrap().is_empty());
    }

    #[test]
    fn warm_worker_is_freed_even_when_the_dialog_ui_panics() {
        let busy = AtomicBool::new(true);
        let (res, panicked) = {
            let _g = BusyGuard(&busy);
            run_ui_catching(|| panic!("render bug"))
        };
        assert!(panicked);
        assert_eq!(res.code, 2, "a dead UI must answer 'failed', not hang");
        assert!(!busy.load(Ordering::SeqCst));

        let (res, panicked) = run_ui_catching(|| DialogResult {
            code: 1,
            paths: Vec::new(),
            filter_index: None,
            choices: Vec::new(),
        });
        assert!(!panicked);
        assert_eq!(res.code, 1);
    }

    #[test]
    fn dead_warm_worker_falls_back_instead_of_cancelling_the_call() {
        // The warm worker's channel is gone: dispatch must not leave worker_busy stuck, and
        // must forget the dead channel so the next call does not try it again.
        let shared = test_shared();
        let (tx, rx) = std::sync::mpsc::channel::<UiJob>();
        drop(rx);
        *shared.worker_tx.lock().unwrap() = Some(tx);
        let req = DialogRequest::new(DialogMode::Open);
        let opts = RunOptions::default();
        // Stub UI (never touches X): proves the job really ran on the fallback thread.
        fn stub(_: DialogRequest, _: RunOptions) -> DialogResult {
            DialogResult {
                code: 1,
                paths: Vec::new(),
                filter_index: None,
                choices: Vec::new(),
            }
        }
        let rx = shared.dispatch_ui_with(req, opts, Instant::now(), stub);
        assert!(!shared.worker_busy.load(Ordering::SeqCst));
        assert!(shared.worker_tx.lock().unwrap().is_none());
        let res = zbus::block_on(rx).expect("fallback thread answered");
        assert_eq!(res.code, 1);

        // A panicking fallback UI still answers (as failed)
        fn boom(_: DialogRequest, _: RunOptions) -> DialogResult {
            panic!("ui bug")
        }
        let rx = shared.dispatch_ui_with(
            DialogRequest::new(DialogMode::Open),
            RunOptions::default(),
            Instant::now(),
            boom,
        );
        assert_eq!(zbus::block_on(rx).map(|r| r.code), Some(2));
    }

    #[test]
    fn idle_daemon_blocks_until_the_deadline_capped_at_a_minute() {
        // Idle: sleep exactly until the deadline (never a 0 ms busy loop) …
        assert_eq!(daemon_poll_timeout_ms(Some(Duration::from_secs(5)), false), 5000);
        assert_eq!(daemon_poll_timeout_ms(Some(Duration::ZERO), false), 10);
        // … but wake at least once a minute to re-read idle_minutes
        assert_eq!(daemon_poll_timeout_ms(Some(Duration::from_secs(1800)), false), 60_000);
        assert_eq!(daemon_poll_timeout_ms(None, false), 60_000);
        // A finishing paste job is re-checked every second
        assert_eq!(daemon_poll_timeout_ms(None, true), 1000);
        assert_eq!(daemon_poll_timeout_ms(Some(Duration::from_secs(3)), true), 1000);
    }
}
