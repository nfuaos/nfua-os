//! A popup (combobox dropdown / context menu) that holds an active pointer + keyboard
//! grab when the snip hotkey fires must not swallow the first snip.
mod common;

use common::*;
use std::sync::atomic::{AtomicBool, Ordering};
use std::sync::Arc;
use x11rb::protocol::Event;

/// Mimics a toolkit popup: override-redirect window + active pointer & keyboard grab;
/// a button press outside the popup closes it (unmap + ungrab) and is consumed.
struct FakePopup {
    closed: Arc<AtomicBool>,
    handle: Option<std::thread::JoinHandle<()>>,
}

impl FakePopup {
    fn open(display: &str) -> Self {
        let (conn, sn) = RustConnection::connect(Some(display)).unwrap();
        let scr = &conn.setup().roots[sn];
        let win = conn.generate_id().unwrap();
        conn.create_window(
            scr.root_depth,
            win,
            scr.root,
            100,
            100,
            300,
            200,
            0,
            xproto::WindowClass::INPUT_OUTPUT,
            scr.root_visual,
            &xproto::CreateWindowAux::new()
                .background_pixel(0x0020_4080)
                .override_redirect(1)
                .event_mask(EventMask::BUTTON_PRESS | EventMask::BUTTON_RELEASE),
        )
        .unwrap();
        conn.map_window(win).unwrap();
        conn.sync().unwrap();
        let gp = conn
            .grab_pointer(
                false,
                win,
                EventMask::BUTTON_PRESS | EventMask::BUTTON_RELEASE | EventMask::POINTER_MOTION,
                GrabMode::ASYNC,
                GrabMode::ASYNC,
                x11rb::NONE,
                x11rb::NONE,
                x11rb::CURRENT_TIME,
            )
            .unwrap()
            .reply()
            .unwrap();
        assert_eq!(gp.status, GrabStatus::SUCCESS);
        let gk = conn
            .grab_keyboard(false, win, x11rb::CURRENT_TIME, GrabMode::ASYNC, GrabMode::ASYNC)
            .unwrap()
            .reply()
            .unwrap();
        assert_eq!(gk.status, GrabStatus::SUCCESS);
        let closed = Arc::new(AtomicBool::new(false));
        let closed2 = closed.clone();
        let handle = std::thread::spawn(move || {
            let dl = Instant::now() + Duration::from_secs(10);
            while Instant::now() < dl {
                match conn.poll_for_event() {
                    Ok(Some(Event::ButtonPress(bp))) => {
                        let inside = (0..300).contains(&bp.event_x) && (0..200).contains(&bp.event_y);
                        if !inside {
                            let _ = conn.ungrab_pointer(x11rb::CURRENT_TIME);
                            let _ = conn.ungrab_keyboard(x11rb::CURRENT_TIME);
                            let _ = conn.unmap_window(win);
                            let _ = conn.sync();
                            closed2.store(true, Ordering::SeqCst);
                            // Keep the connection alive a bit like a real app would.
                            std::thread::sleep(Duration::from_millis(1500));
                            return;
                        }
                    }
                    Ok(Some(_)) => {}
                    Ok(None) => std::thread::sleep(Duration::from_millis(2)),
                    Err(_) => return,
                }
            }
        });
        Self { closed, handle: Some(handle) }
    }
}

impl Drop for FakePopup {
    fn drop(&mut self) {
        if let Some(h) = self.handle.take() {
            let _ = h.join();
        }
    }
}

fn png_count(dir: &Path) -> usize {
    fs::read_dir(dir)
        .map(|rd| {
            rd.flatten()
                .filter(|e| e.path().extension().is_some_and(|x| x == "png"))
                .count()
        })
        .unwrap_or(0)
}

#[test]
fn first_snip_under_open_popup_grab_captures_on_first_drag() {
    let mut env = HiddenXvfb::start("snip-popup");
    env.start_daemon();
    let (conn, _sn) = RustConnection::connect(Some(&env.display)).unwrap();
    xtest_move(&conn, 1000, 900);

    let popup = FakePopup::open(&env.display);
    let before = png_count(&env.shots);

    assert_eq!(
        ipc::ask(&env.sock(), "snip watcher -", Duration::from_secs(5)),
        AskResult::Reply("ok".into())
    );
    std::thread::sleep(Duration::from_millis(80));
    let st = env.status();
    assert_eq!(st["overlay_open"], Value::Bool(true), "overlay must open under a popup grab");

    // The user's very first drag on the overlay.
    xtest_move(&conn, 1200, 1000);
    std::thread::sleep(Duration::from_millis(40));
    xtest_btn(&conn, 1, true);
    std::thread::sleep(Duration::from_millis(60));
    for i in 1..=8 {
        xtest_move(&conn, 1200 + i * 50, 1000 + i * 40);
        std::thread::sleep(Duration::from_millis(20));
    }
    xtest_btn(&conn, 1, false);
    std::thread::sleep(Duration::from_millis(400));

    assert!(popup.closed.load(Ordering::SeqCst), "fake popup should have closed on outside click");
    let st = env.status();
    assert_eq!(st["overlay_open"], Value::Bool(false), "first drag must finish the snip");
    assert_eq!(png_count(&env.shots), before + 1, "first drag must save exactly one PNG");
    drop(popup);
}
