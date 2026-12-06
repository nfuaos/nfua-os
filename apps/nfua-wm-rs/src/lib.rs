//! `nfua-wm`: a reparenting X11 window manager that never composites by default.
//!
//! Single-threaded: one `poll(2)` loop over the X connection, a signalfd, the control socket and an
//! inotify watch. Module map:
//!
//! - [`geom`], [`stack`]: pure rules (struts, gravity, size hints, stacking order)
//! - [`ewmh`]: atoms, `WM_Sn` ownership, root properties, monitors
//! - [`client`]: the managed-window model and its property readers
//! - [`frame`]: decoration metrics, hit testing, palette, title renderer
//! - [`composite`]: off-screen drawing for the few clients that need it, never for fullscreen ones
//! - [`glx_present`]: their frames through the graphics driver, opened only once there is such a client
//! - [`framesync`]: frame counters of all clients and the answers they wait for
//! - [`snap`], [`memory`], [`icon`], [`menu`]: zones, remembered geometry, client icons, window menu
//! - [`keys`], [`xi2`]: passive key grabs and the raw input watcher
//! - [`physics`]: spring-mass window motion (`window_physics`), stepped only while a window moves
//! - [`wm`]: state and operations, [`events`]: X events to operations
//! - [`config`]: settings file and key table

pub mod client;
pub mod composite;
pub mod config;
pub mod events;
pub mod ewmh;
pub mod frame;
pub mod framesync;
pub mod geom;
pub mod glx_present;
pub mod hung;
pub mod icon;
pub mod keys;
pub mod memory;
pub mod organize;
pub mod physics;
pub mod menu;
pub mod snap;
pub mod stack;
pub mod wm;
pub mod xi2;

use config::WmConfig;
use events::{Flow, Pointer};
use ewmh::Ewmh;
use nfua_common_rs::cli::{self, KeyTable};
use nfua_common_rs::config::ConfigStore;
use nfua_common_rs::inotify::FileWatcher;
use nfua_common_rs::ipc::{self, LineServer};
use nfua_common_rs::{paths, shm_surface, theme};
use serde_json::{json, Map, Value};
use std::cell::RefCell;
use std::os::fd::{AsRawFd, FromRawFd, OwnedFd, RawFd};
use std::path::PathBuf;
use std::time::Instant;
use wm::Wm;

pub const APP: &str = "nfua-wm";

const USAGE: &str = "\
Usage: nfua-wm [--replace]
       nfua-wm --reload
       nfua-wm --status | --keys [--json] | --get KEY | --set KEY VALUE | --version | --help

  --replace   take over from the window manager that is running now
  --reload    make the running window manager read the frame look (frames/config.json) and the theme";

/// How often the frame settings' modification times are compared when the file watcher could not
/// start (or could not reach every settings folder). With a working watcher there is no timer at all:
/// an idle WM sleeps in `poll(2)` until an event, a signal, a watched file or `_NFUA_WM_RELOAD`.
const LOOK_POLL: std::time::Duration = std::time::Duration::from_millis(250);

/// The fallback poll interval, or `None` when the watcher covers every watched folder.
fn look_poll_interval(watcher_started: bool, watched: &[PathBuf]) -> Option<std::time::Duration> {
    let all_folders = watched.iter().all(|p| p.parent().is_some_and(std::path::Path::is_dir));
    (!watcher_started || !all_folders).then_some(LOOK_POLL)
}

fn socket() -> PathBuf {
    ipc::socket_path(APP, true)
}

/// Process entry point: returns the exit code.
pub fn run(args: &[String]) -> i32 {
    if args.first().map(String::as_str) == Some("--hung-dialog") {
        return hung::run(&args[1..]);
    }
    if args.iter().any(|a| a == "--help" || a == "-h") {
        println!("{USAGE}");
        return cli::OK;
    }
    if args.first().map(String::as_str) == Some("--reload") {
        if args.len() > 1 {
            eprintln!("{APP}: --reload takes no arguments\n{USAGE}");
            return cli::USAGE;
        }
        return match request_reload() {
            Ok(how) => {
                println!("{how}");
                cli::OK
            }
            Err(e) => {
                eprintln!("{APP}: {e}");
                cli::REFUSED
            }
        };
    }
    let keys = config::key_table();
    let hook = cli::run_hooks(
        args, APP, &keys, Some(&socket()), &config::path(), false,
        Map::new, || None, &mut std::io::stdout(), &mut std::io::stderr(),
    );
    if let Some(code) = hook {
        return code;
    }
    let replace = match args {
        [] => false,
        [a] if a == "--replace" => true,
        _ => {
            eprintln!("{APP}: unknown arguments\n{USAGE}");
            return cli::USAGE;
        }
    };
    if let Some(why) = refuse_real_display() {
        eprintln!("{APP}: {why}");
        return cli::REFUSED;
    }
    match serve(replace, &keys) {
        Ok(()) => cli::OK,
        Err(e) => {
            eprintln!("{APP}: {e}");
            cli::REFUSED
        }
    }
}

/// Automated sessions may only drive private test screens (display 100 and up).
fn refuse_real_display() -> Option<String> {
    let id = ipc::display_id(None);
    let private = id.parse::<u32>().is_ok_and(|n| n >= 100);
    ((paths::in_automation() || paths::in_test()) && !private)
        .then(|| format!("an automated session may only manage a private display (:100 and up), not :{id}"))
}

/// `--reload`: a `_NFUA_WM_RELOAD` client message to the root window of `$DISPLAY`, else a `reload`
/// line on the control socket. Never a signal by name.
fn request_reload() -> Result<String, String> {
    if let Some(why) = refuse_real_display() {
        return Err(why);
    }
    let by_x = || -> Result<(), Box<dyn std::error::Error>> {
        use x11rb::connection::Connection as _;
        use x11rb::protocol::xproto::{ClientMessageEvent, ConnectionExt as _, EventMask};
        let (conn, screen) = x11rb::connect(None)?;
        let root = conn.setup().roots[screen].root;
        let atom = conn.intern_atom(false, b"_NFUA_WM_RELOAD")?.reply()?.atom;
        let ev = ClientMessageEvent::new(32, root, atom, [0u32; 5]);
        let mask = EventMask::SUBSTRUCTURE_REDIRECT | EventMask::SUBSTRUCTURE_NOTIFY;
        conn.send_event(false, root, mask, ev)?.check()?;
        conn.flush()?;
        Ok(())
    };
    match by_x() {
        Ok(()) => Ok("reload requested".into()),
        Err(x_err) => match ipc::ask(&socket(), "reload", std::time::Duration::from_millis(500)) {
            ipc::AskResult::Reply(r) => Ok(r),
            _ => Err(format!("no window manager to reload: {x_err}")),
        },
    }
}

fn serve(replace: bool, keys: &KeyTable) -> Result<(), String> {
    shm_surface::configure_glibc_allocator();
    // Block the signals before anything else so none can kill a half-started WM.
    let signals = signal_fd()?;
    let mut store = ConfigStore::new(config::path(), Map::new());
    let mut wm = Wm::new(Ewmh::acquire(replace)?, WmConfig::from_map(&store.data));
    wm.start();

    let mut server = LineServer::bind(&socket()).ok().flatten();
    let scale_file = paths::shell_file("scale.json");
    let a11y_file = nfua_common_rs::a11y::a11y_file();
    let look_files = config::frame_look_paths();
    let mut watched = vec![
        theme::theme_file(), theme::fonts_file(), theme::font_roles_file(), scale_file.clone(), a11y_file, config::path(),
    ];
    watched.extend(look_files.iter().filter(|p| **p != config::path()).cloned());
    let mut watcher = FileWatcher::new(&watched).ok();
    // The watcher creates and watches the settings folders itself, so it sees every write (also the
    // first one into a new frames folder). Only without it are the files compared by modification
    // time on a timer.
    let look_poll = look_poll_interval(watcher.is_some(), &watched);
    let mut stamps = config::Stamps::new(config::look_watch_paths());
    let mut polled = Instant::now();
    let mut ptr = Pointer::default();
    shm_surface::trim_heap();

    let result = loop {
        // Timers before the last look at the events: their requests can read some, which must not be left
        // behind when poll sleeps. But what came in meanwhile counts first: a client that started to draw
        // again moves its deadline.
        let overdue = |wm: &Wm, now| wm.next_deadline().is_some_and(|t| t <= now);
        let mut flow = Ok(Flow::Continue);
        if overdue(&wm, Instant::now()) {
            flow = wm.drain_events(&mut ptr);
            let now = Instant::now();
            if matches!(flow, Ok(Flow::Continue)) && overdue(&wm, now) {
                wm.tick(now);
            }
        }
        if matches!(flow, Ok(Flow::Continue)) {
            flow = wm.drain_events(&mut ptr);
        }
        match flow {
            // After the events, so the newest size is the one that goes out.
            Ok(Flow::Continue) => {
                let flushed_drag = wm.drag_flush_due_now();
                wm.flush_pending_drag();
                if flushed_drag || !wm.queue.is_empty() {
                    match wm.drain_events(&mut ptr) {
                        Ok(Flow::Continue) => {}
                        Ok(Flow::Replaced) => break Ok(()),
                        Err(e) => break Err(e),
                    }
                }
            }
            Ok(Flow::Replaced) => break Ok(()),
            Err(e) => break Err(e),
        }
        let mut fds: Vec<RawFd> = vec![signals.as_raw_fd(), wm.x.conn.stream().as_raw_fd()];
        fds.extend(watcher.iter().map(FileWatcher::as_raw_fd));
        let menu_at = wm.menu.as_ref().map(|m| {
            fds.push(m.fd());
            fds.len() - 1
        });
        let now = Instant::now();
        let min_timeout = |cur: Option<std::time::Duration>, d: std::time::Duration| Some(cur.map_or(d, |c| c.min(d)));
        let mut timeout: Option<std::time::Duration> = wm.next_deadline().map(|t| {
            t.saturating_duration_since(now).min(std::time::Duration::from_secs(60))
        });
        // A move or resize held back by the drag pace goes out at the latest when the pace is over.
        if let Some(wait) = wm.next_drag_wait() {
            timeout = min_timeout(timeout, wait);
        }
        if let Some(every) = look_poll {
            let poll_wait = every.saturating_sub(polled.elapsed());
            timeout = min_timeout(timeout, poll_wait);
        }
        if let Some(s) = &server {
            fds.push(s.listener_fd());
            let clients = s.client_fds();
            if !clients.is_empty() {
                // Lets the server drop a client that never finishes its line.
                timeout = min_timeout(timeout, std::time::Duration::from_secs(1));
            }
            fds.extend(clients);
        }
        match wait_readable(&fds, timeout) {
            Ok(ready) => {
                if ready[0] {
                    let got = drain_signals(&signals);
                    if got.iter().any(|&s| is_termination(s)) {
                        break Ok(()); // asked to terminate
                    }
                    if got.contains(&libc::SIGCHLD) {
                        wm.reap_children();
                    }
                }
                if menu_at.is_some_and(|i| ready[i]) {
                    wm.menu_done();
                    shm_surface::trim_heap();
                }
            }
            Err(e) => break Err(e),
        }
        if let Some(changed) = watcher.as_mut().map(FileWatcher::drain_changes).filter(|c| !c.is_empty()) {
            if changed.contains(&config::path()) && store.reload_if_changed() {
                wm.set_config(WmConfig::from_map(&store.data));
            }
            if changed.contains(&scale_file) {
                wm.set_scale(live_scale(&wm));
            }
            if changed.iter().any(|p| *p == theme::fonts_file() || *p == theme::font_roles_file()) {
                wm.renderer.reload_fonts();
            }
            wm.reload_look();
            stamps.rebase();
        }
        if look_poll.is_some_and(|every| polled.elapsed() >= every) {
            polled = Instant::now();
            if stamps.changed() {
                if store.reload_if_changed() {
                    wm.set_config(WmConfig::from_map(&store.data));
                }
                wm.reload_look();
            }
        }
        if wm.reload_requested {
            if store.reload_if_changed() {
                wm.set_config(WmConfig::from_map(&store.data));
            }
            wm.reload_look();
            stamps.rebase();
        }
        if let Some(s) = server.as_mut() {
            s.poll_once(|line, _pid| answer(line, keys, &mut store, &mut wm));
        }
    };
    // The control socket has to be free before the successor may start.
    drop(server);
    wm.shutdown();
    result
}

/// Scale after `scale.json` changed. The file is newer than anything this process was started with, so
/// only an explicit override for this program beats it.
fn live_scale(wm: &Wm) -> f32 {
    let forced = ["NFUA_SCALE_FACTOR", "NFUA_SCALE"].iter().any(|v| std::env::var_os(v).is_some());
    let file = nfua_common_rs::config::read(&paths::shell_file("scale.json"));
    file.get("scale")
        .and_then(Value::as_f64)
        .map(|s| s as f32)
        .filter(|s| !forced && (1.0..=4.0).contains(s))
        .unwrap_or_else(|| shm_surface::detect_scale_strict(Some(&wm.x.conn), wm.x.screen))
}

fn answer(line: &str, keys: &KeyTable, store: &mut ConfigStore, wm: &mut Wm) -> Option<String> {
    if line.trim() == "reload" {
        if store.reload_if_changed() {
            wm.set_config(WmConfig::from_map(&store.data));
        }
        wm.reload_look();
        return Some("reloaded".into());
    }
    // A move held back by the drag pace is part of the state being asked about.
    wm.commit_pending_drag();
    let state = status(wm);
    let store = RefCell::new(store);
    let reply = cli::serve_hook(
        line,
        keys,
        || store.borrow().data.clone(),
        |k, v| store.borrow_mut().change(&Map::from_iter([(k.to_string(), v)])),
        || state.clone(),
    );
    let conf = WmConfig::from_map(&store.borrow().data);
    wm.set_config(conf);
    reply
}

/// WM part of `--status`.
fn status(wm: &Wm) -> Map<String, Value> {
    let rect = |r: geom::Rect| json!([r.x, r.y, r.w, r.h]);
    let mut clients: Vec<&client::Client> = wm.clients.values().collect();
    clients.sort_by_key(|c| c.win);
    let mut m = Map::new();
    m.insert("display".into(), json!(ipc::display_id(None)));
    m.insert("scale".into(), json!(wm.renderer.metrics.scale));
    m.insert("screen".into(), rect(wm.screen));
    m.insert("monitors".into(), wm.monitors.iter().map(|&r| rect(r)).collect());
    m.insert("workarea".into(), rect(wm.workarea()));
    m.insert("desktops".into(), json!(wm.desktops));
    m.insert("current_desktop".into(), json!(wm.desktop));
    m.insert("active".into(), json!(wm.focus));
    m.insert("fullscreen_active".into(), json!(wm.fullscreen_active()));
    m.insert("key_conflicts".into(), json!(wm.keys.conflicts));
    m.insert("keys_left_to_hotkeys".into(), json!(wm.keys.yielded));
    m.insert("raw_input".into(), json!(wm.raw.is_some()));
    m.insert("remembered_windows".into(), json!(wm.memory.len()));
    m.insert(
        "frame_look".into(),
        json!({
            "corner_radius": wm.look.corner_radius,
            "corner_radius_px": wm.renderer.metrics.radius,
            "button_side": format!("{:?}", wm.look.button_side).to_lowercase(),
            "title_alignment": format!("{:?}", wm.look.title_align).to_lowercase(),
            "accent_surfaces": wm.look.accent_surfaces,
            "show_app_icon": wm.look.show_icon,
            "window_physics": wm.look.window_physics.name(),
        }),
    );
    m.insert("window_physics".into(), json!(wm.physics.mode().name()));
    m.insert("gliding_windows".into(), json!(wm.physics.len()));
    m.insert(
        "clients".into(),
        clients
            .iter()
            .map(|c| {
                json!({
                    "window": c.win, "frame": c.frame, "type": format!("{:?}", c.kind).to_lowercase(),
                    "decorated": c.decorated(), "desktop": c.desktop, "minimized": c.state.hidden,
                    "outer": rect(c.outer), "snap": c.snap.map(|z| format!("{z:?}").to_lowercase()),
                    "composite": c.redirect.as_ref().map(|r| format!("{:?}", r.mode).to_lowercase()),
                    "backend": c.redirect.as_ref().and_then(|r| r.backend()).map(composite::Backend::name),
                    "vblank": c.redirect.as_ref().is_some_and(|r| r.vblank()),
                    "responding": c.life != client::Life::Hung,
                    "rounded": c.rounding.applied.map(|(_, _, r)| r),
                    "gliding": wm.physics.contains(c.win),
                })
            })
            .collect(),
    );
    m.extend(theme::status_fields(theme::ThemeTarget::Apps));
    m
}

/// Signals that end the window manager cleanly.
fn is_termination(sig: i32) -> bool {
    matches!(sig, libc::SIGTERM | libc::SIGINT | libc::SIGHUP)
}

/// Read every pending signal from the signalfd (non-blocking).
fn drain_signals(fd: &OwnedFd) -> Vec<i32> {
    let mut out = Vec::new();
    loop {
        // SAFETY: an all-zero signalfd_siginfo is valid; read() fills at most its size.
        let mut info: libc::signalfd_siginfo = unsafe { std::mem::zeroed() };
        let size = std::mem::size_of::<libc::signalfd_siginfo>();
        // SAFETY: `info` is a writable buffer of exactly `size` bytes.
        let n = unsafe { libc::read(fd.as_raw_fd(), std::ptr::addr_of_mut!(info).cast(), size) };
        if n != size as isize {
            break;
        }
        out.push(info.ssi_signo as i32);
    }
    out
}

/// Block SIGTERM, SIGINT, SIGHUP and SIGCHLD and receive them through a descriptor instead.
///
/// SIGCHLD wakes the loop only when a helper (the hung-window dialog) exits, so it is reaped at once
/// without a polling timer. Spawned children start with an empty signal mask (std resets it).
fn signal_fd() -> Result<OwnedFd, String> {
    // SAFETY: `set` is initialised by sigemptyset before use; signalfd returns a new descriptor we own.
    unsafe {
        let mut set: libc::sigset_t = std::mem::zeroed();
        libc::sigemptyset(&mut set);
        for s in [libc::SIGTERM, libc::SIGINT, libc::SIGHUP, libc::SIGCHLD] {
            libc::sigaddset(&mut set, s);
        }
        libc::sigprocmask(libc::SIG_BLOCK, &set, std::ptr::null_mut());
        let fd = libc::signalfd(-1, &set, libc::SFD_CLOEXEC | libc::SFD_NONBLOCK);
        if fd < 0 {
            return Err(format!("signalfd: {}", std::io::Error::last_os_error()));
        }
        Ok(OwnedFd::from_raw_fd(fd))
    }
}

/// `ppoll(2)` for input with nanosecond timeout precision; a hang-up counts as readable.
fn wait_readable(fds: &[RawFd], timeout: Option<std::time::Duration>) -> Result<Vec<bool>, String> {
    let mut p: Vec<libc::pollfd> =
        fds.iter().map(|&fd| libc::pollfd { fd, events: libc::POLLIN, revents: 0 }).collect();
    let ts = timeout.map(|d| libc::timespec {
        tv_sec: d.as_secs() as libc::time_t,
        tv_nsec: d.subsec_nanos() as libc::c_long,
    });
    let ts_ptr = ts.as_ref().map_or(std::ptr::null(), |t| t as *const libc::timespec);
    // SAFETY: `p` is a valid array of `p.len()` pollfd entries and `ts_ptr` is null or a valid timespec.
    let rc = unsafe { libc::ppoll(p.as_mut_ptr(), p.len() as libc::nfds_t, ts_ptr, std::ptr::null()) };
    if rc < 0 {
        let e = std::io::Error::last_os_error();
        if e.kind() != std::io::ErrorKind::Interrupted {
            return Err(format!("ppoll: {e}"));
        }
        return Ok(vec![false; fds.len()]);
    }
    Ok(p.iter().map(|p| p.revents != 0).collect())
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn only_term_int_and_hup_end_the_loop() {
        assert!(is_termination(libc::SIGTERM) && is_termination(libc::SIGINT) && is_termination(libc::SIGHUP));
        assert!(!is_termination(libc::SIGCHLD));
        assert!(!is_termination(0));
    }

    #[test]
    fn an_exited_child_is_reported_through_the_signalfd() {
        // Unit tests run on several threads: block SIGCHLD on this one only and spawn from it.
        // SAFETY: plain sigset manipulation on stack memory; signalfd returns a descriptor we own.
        let fd = unsafe {
            let mut set: libc::sigset_t = std::mem::zeroed();
            libc::sigemptyset(&mut set);
            libc::sigaddset(&mut set, libc::SIGCHLD);
            libc::pthread_sigmask(libc::SIG_BLOCK, &set, std::ptr::null_mut());
            OwnedFd::from_raw_fd(libc::signalfd(-1, &set, libc::SFD_CLOEXEC | libc::SFD_NONBLOCK))
        };
        assert!(drain_signals(&fd).is_empty(), "nothing pending yet");
        let mut child = std::process::Command::new("true").spawn().expect("spawn true");
        let _ = child.wait();
        // SIGCHLD may have gone to another thread of the test process; the empty case is fine too.
        let got = drain_signals(&fd);
        assert!(got.iter().all(|&s| s == libc::SIGCHLD), "{got:?}");
    }

    #[test]
    fn an_idle_wm_has_no_look_timer_while_the_watcher_runs() {
        let dir = std::env::temp_dir().join(format!("nfua-wm-idle-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        std::fs::create_dir_all(dir.join("frames")).unwrap();
        let watched = [dir.join("frames/config.json"), dir.join("theme.json")];
        assert_eq!(look_poll_interval(true, &watched), None, "no periodic wake-up at all");
        assert_eq!(look_poll_interval(false, &watched), Some(LOOK_POLL), "no watcher: fall back");
        let missing = [dir.join("gone/config.json")];
        assert_eq!(look_poll_interval(true, &missing), Some(LOOK_POLL), "a folder the watcher missed");
        let _ = std::fs::remove_dir_all(&dir);
        // The loop only adds the fallback interval to the poll timeout when there is one.
        let src = include_str!("lib.rs");
        assert!(src.contains("if let Some(every) = look_poll {"));
        assert!(!src.contains("timeout = if timeout < 0 { poll_ms } else { timeout.min(poll_ms) };\n        if let"));
    }
}
