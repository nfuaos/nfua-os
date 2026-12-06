//! Window manager state: adopting, framing, placing, stacking, focusing and releasing clients.

use crate::client::{Client, Life, Rounding, State, WinType};
use crate::composite::{self, Engine, Facts, Mode};
use crate::framesync::{self, FrameSync};
use crate::config::{FocusMode, FrameLook, WmConfig};
use crate::ewmh::{Ewmh, ALL_DESKTOPS};
use crate::frame::{self, Button, Buttons, Corner, Metrics, Renderer, TitleLook};
use crate::geom::{
    self, centred, clamp_into, client_origin_without_frame, frame_origin, Extents, Rect, ResizeEdges, Strut,
};
use crate::hung::HungDialogs;
use crate::keys::{Action, Keys};
use crate::memory::{self, Memory};
use crate::menu::{self, Choice};
use crate::organize::{
    self, GluedPartner, LayoutFlyout, LayoutId, PowerZonesInput, PowerZonesOverlay, SeamCandidate,
    TilePlacement,
    TileRect, TopSnapBar,
};
use crate::physics::{self, Appearance, DragVelocity, PhysicsMode, PhysicsWorld};
use crate::snap::{self, Dir, Magnet, Preview, Step, Target, Zone};
use crate::stack;
use crate::xi2::{self, Watcher};
use nfua_common_rs::shm_surface::detect_scale_strict;
use nfua_common_rs::theme;
use nfua_common_rs::xcursor::{CursorKind, CursorManager};
use std::collections::{HashMap, HashSet, VecDeque};
use std::sync::Arc;
use std::time::{Duration, Instant};
use x11rb::connection::Connection;
use x11rb::protocol::damage::{self, ReportLevel};
use x11rb::protocol::shape::{self, SK, SO};
use x11rb::protocol::xproto::{
    AtomEnum, BackPixmap, ButtonIndex, ChangeWindowAttributesAux, ClientMessageEvent, ClipOrdering,
    ConfigureNotifyEvent, ConfigureWindowAux, ConnectionExt as _, CreateGCAux, CreateWindowAux, EventMask, GrabMode,
    GrabStatus, Gravity, InputFocus, MapState, ModMask, PropMode, Rectangle, SetMode, StackMode, Window,
    WindowClass, CONFIGURE_NOTIFY_EVENT,
};
use x11rb::protocol::Event;
use x11rb::wrapper::ConnectionExt as _;
use x11rb::CURRENT_TIME;

const WM_STATE_WITHDRAWN: u32 = 0;
const WM_STATE_NORMAL: u32 = 1;
pub const WM_STATE_ICONIC: u32 = 3;

/// A client that leaves a ping unanswered this long counts as hung.
const PING_TIMEOUT: Duration = Duration::from_secs(5);
/// New windows whose frame would start this close (logical px, both axes) to an open one cascade.
const CASCADE_NEAR_LPX: i32 = 16;

/// Buttons that focus and raise on click; the wheel scrolls without focusing.
const FOCUS_BUTTONS: [ButtonIndex; 3] = [ButtonIndex::M1, ButtonIndex::M2, ButtonIndex::M3];

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum DragOp {
    Move,
    Resize(ResizeEdges),
}

/// Fallback time between two resizes sent to the client during an interactive resize (~83 Hz) when
/// no display refresh interval is supplied. Active drags override this with `self.sync.refresh()`.
pub const RESIZE_PACE_MS: u64 = 12;
const RESIZE_PACE: Duration = Duration::from_millis(RESIZE_PACE_MS);
/// Keep the MIT-SHM scratch surface allocated for 2 s after drags, glides, or hover paints end so
/// rapid animations never destroy and recreate shared memory every frame.
const SHM_IDLE_GRACE: Duration = Duration::from_secs(2);

/// Maximum wait for a client's `_NET_WM_SYNC_REQUEST` counter acknowledgment before advancing an
/// interactive resize anyway, so a stalled or slow application never freezes resizing.
pub const RESIZE_SYNC_TIMEOUT_MS: u64 = 40;
const RESIZE_SYNC_TIMEOUT: Duration = Duration::from_millis(RESIZE_SYNC_TIMEOUT_MS);

/// In-flight `_NET_WM_SYNC_REQUEST` handshake gating the next interactive resize configure.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct SyncWait {
    pub win: Window,
    pub target: i64,
    pub extended: bool,
    pub sent_at: Instant,
}

impl SyncWait {
    pub fn satisfied_by(&self, win: Window, value: i64) -> bool {
        self.win == win && framesync::sync_reached(value, self.target, self.extended)
    }

    pub fn expired(&self, now: Instant) -> bool {
        now.saturating_duration_since(self.sent_at) >= RESIZE_SYNC_TIMEOUT
    }

    pub fn due(&self) -> Instant {
        self.sent_at + RESIZE_SYNC_TIMEOUT
    }
}

/// Least time between two moves sent to the server during an interactive move (~250 Hz, above the
/// refresh rate of any monitor in use). A 4000 / 8000 Hz mouse otherwise sends a `ConfigureWindow`,
/// a synthetic `ConfigureNotify` and a flush every 0.25 / 0.125 ms; the server's copy queue falls
/// behind and the window trails the pointer like jelly for the first second of the drag. The first
/// move goes out at once, a held-back one at the latest when the pace is over (and on release).
pub const MOVE_PACE_MS: u64 = 4;
const MOVE_PACE: Duration = Duration::from_millis(MOVE_PACE_MS);

/// Hovering the Maximize button this long opens the Snap Layouts Flyout.
const MAX_HOVER_DELAY: Duration = Duration::from_millis(350);
/// Grace window when moving the pointer from the Maximize button down into the Flyout.
const FLYOUT_LEAVE_GRACE: Duration = Duration::from_millis(240);

/// Interactive move or resize in progress (pointer actively grabbed).
#[derive(Debug, Clone, Copy)]
pub struct Drag {
    pub win: Window,
    pub op: DragOp,
    start: (i32, i32),
    origin: Rect,
    /// Outer frame rect at drag start (used by glued seam resize).
    origin_outer: Rect,
    /// Original pre-snap floating geometry preserved during glued seam resize.
    glued_float: Option<Rect>,
    /// The pointer left the click threshold.
    began: bool,
    /// Snap zone under the pointer, applied on release.
    target: Option<Target>,
    /// Glue at the left and right screen edge (moves only).
    magnet: Magnet,
    /// When the last geometry went to the server.
    last_apply_at: Option<Instant>,
    /// Pending `_NET_WM_SYNC_REQUEST` ack awaited before sending the next resize configure.
    sync_wait: Option<SyncWait>,
    /// `float` holds a geometry the server has not got yet.
    pending: bool,
    /// Snap preview colour, read from the theme once per drag (not on every zone change).
    accent: Option<u32>,
    /// The window was gliding when it was grabbed: its floating geometry before it was stopped, given
    /// back (and the glide resumed) when the press turns out to be a plain click.
    resume: Option<Rect>,
    /// Pointer button index that started the drag (`1..=3`); wheel/other releases cannot end it.
    pub drag_button: Option<u8>,
    /// Minimum interval between resize configures for this drag (paced from the monitor refresh).
    resize_pace: Duration,
}

impl Drag {
    fn new(win: Window, op: DragOp, start: (i32, i32), origin: Rect) -> Self {
        Self {
            win, op, start, origin, origin_outer: origin, glued_float: None,
            began: false, target: None, magnet: Magnet::default(),
            last_apply_at: None, sync_wait: None, pending: false, accent: None, resume: None,
            drag_button: None, resize_pace: RESIZE_PACE,
        }
    }

    /// Least time between two geometries of this drag.
    fn pace(&self) -> Duration {
        match self.op {
            DragOp::Move => MOVE_PACE,
            DragOp::Resize(_) => self.resize_pace,
        }
    }

    /// Whether a new geometry may go to the server at `now`: the first at once, then once per pace,
    /// and for sync-capable resize clients not before the previous frame is acknowledged or timed out.
    fn may_apply(&self, now: Instant) -> bool {
        let pace_ok = self.last_apply_at.is_none_or(|t| now.saturating_duration_since(t) >= self.pace());
        let sync_ok = self.sync_wait.is_none_or(|w| w.expired(now));
        pace_ok && sync_ok
    }

    /// Note a new geometry in `float` at `now`; `applied` = it went to the server.
    fn note_geometry(&mut self, now: Instant, applied: bool) {
        if applied {
            self.last_apply_at = Some(now);
            if self.sync_wait.is_some_and(|w| w.expired(now)) {
                self.sync_wait = None;
            }
        }
        self.pending = !applied;
    }

    /// Duration until the held-back geometry is due, if one is held back.
    fn wait(&self, now: Instant) -> Option<Duration> {
        if !self.pending {
            return None;
        }
        let pace_due = self.last_apply_at.map_or(now, |t| t + self.pace());
        let due = self.sync_wait.map_or(pace_due, |w| pace_due.max(w.due()));
        Some(due.saturating_duration_since(now))
    }

    /// Milliseconds (rounded up) until the held-back geometry is due, if one is held back.
    fn wait_ms(&self, now: Instant) -> Option<i32> {
        self.wait(now).map(|d| d.as_micros().div_ceil(1000) as i32)
    }
}

/// Why a client leaves our management.
#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum Leave {
    /// The WM is exiting: hand it back to the root, mapped, states intact.
    Release,
    /// The client withdrew its window.
    Withdrawn,
    /// The window is destroyed or was taken by another parent.
    Gone,
}

/// Optional new position / size of a geometry request, in client terms.
#[derive(Debug, Clone, Copy, Default)]
pub struct GeomRequest {
    pub x: Option<i32>,
    pub y: Option<i32>,
    pub w: Option<i32>,
    pub h: Option<i32>,
    pub gravity: Option<Gravity>,
    /// Apply the client's size hints (pager and user requests, not the client's own).
    pub constrain: bool,
}

pub struct Wm {
    pub x: Ewmh,
    pub conf: WmConfig,
    pub renderer: Renderer,
    pub cursors: CursorManager,
    pub screen: Rect,
    pub monitors: Vec<Rect>,
    pub clients: HashMap<Window, Client>,
    pub frames: HashMap<Window, Window>,
    /// Mapping order (`_NET_CLIENT_LIST`).
    list: Vec<Window>,
    /// Raise order, oldest first; input of [`stack::order`].
    raised: Vec<Window>,
    /// Bottom-to-top order the server currently has.
    stacked: Vec<Window>,
    pub focus: Option<Window>,
    /// Most recently focused last.
    mru: Vec<Window>,
    pub desktops: u32,
    pub desktop: u32,
    pub showing_desktop: bool,
    pub hover: Option<(Window, Button)>,
    pub pressed: Option<(Window, Button)>,
    pub drag: Option<Drag>,
    /// Events read while waiting for a server timestamp.
    pub queue: VecDeque<Event>,
    struts: Vec<Strut>,
    engine: Engine,
    /// The proprietary discrete GPU kernel driver is loaded (probed once at start).
    vendor_gpu: bool,
    /// Frame counters of all windows that have one.
    pub sync: FrameSync,
    /// Clients whose need for off-screen drawing has to be looked at again.
    pub recheck: HashSet<Window>,
    /// Resize ring windows and their clients.
    pub grips: HashMap<Window, Window>,
    pub memory: Memory,
    pub keys: Keys,
    pub raw: Option<Watcher>,
    pub menu: Option<menu::Open>,
    preview: Preview,
    /// Top-Edge Snap Bar shown while dragging a window near top-center.
    top_bar: TopSnapBar,
    /// Snap Layouts Flyout opened by hovering Maximize or pressing Super+Z.
    pub flyout: Option<LayoutFlyout>,
    /// Full-screen Shift-drag Power Zones overlay.
    power_zones: PowerZonesOverlay,
    /// Armed deadline to open the Maximize-hover Flyout (0% idle CPU when None).
    max_hover_due: Option<(Window, Instant)>,
    /// Short grace deadline before closing a hover-opened Flyout after the pointer leaves Maximize.
    flyout_leave_due: Option<Instant>,
    /// Adjacent snapped windows moving in lockstep during a glued seam resize.
    glued: Vec<GluedPartner>,
    /// Workareas of the monitors for the edge magnet, reused on every motion of a move.
    drag_areas: Vec<Rect>,
    /// Open menus and switchers of the shell that manage themselves, and where they opened.
    shell_popups: HashMap<Window, Rect>,
    /// Dock that holds the keyboard right now.
    pub focused_dock: Option<Window>,
    /// Deadline until which the root cursor shows animated `AppStarting` (arrow + spinner).
    pub app_starting_until: Option<Instant>,
    /// Detached `--hung-dialog` helpers currently open per client window.
    hung_dialogs: HungDialogs,
    /// Last published value of root `_NFUA_FULLSCREEN_ACTIVE`.
    fullscreen_active: Option<bool>,
    /// When Alt+F4 on the desktop last started the Shut Down box (key repeat starts it once).
    shutdown_dialog_at: Option<Instant>,
    /// Frame look from the frames settings (corners, button side, title, accent).
    pub look: FrameLook,
    /// `_NFUA_WM_RELOAD` arrived: the main loop reads the settings again.
    pub reload_requested: bool,
    /// Windows gliding to their geometry (`window_physics`); empty = no frame timer at all.
    pub physics: PhysicsWorld,
    /// Geometry changes made now glide (set only around user transitions: snap, maximize, restore,
    /// window keys, release of a drag).
    motion: bool,
    /// Release speed of the drag that is being finished, handed to the spring it starts.
    throw: Option<(f64, f64)>,
    /// Pointer samples of the current move, for the release speed.
    pointer_track: DragVelocity,
    /// Reused buffers of the frame tick (no allocation per frame).
    motion_ids: Vec<Window>,
    settled_ids: Vec<Window>,
    /// Windows that just opened and may get the pop-in once they turn out to be shown through OpenGL.
    opening: HashMap<Window, Instant>,
    /// Deadline to release the scratch MIT-SHM title/overlay surface after idle grace.
    shm_idle_at: Option<Instant>,
}

impl Wm {
    pub fn new(x: Ewmh, conf: WmConfig) -> Self {
        let scale = detect_scale_strict(Some(&x.conn), x.screen).max(1.0);
        let depth = x.conn.setup().roots[x.screen].root_depth;
        let look = FrameLook::current();
        let metrics = Metrics::new(scale, conf.titlebar_height)
            .with_look(look.button_side, look.corner_radius)
            .with_style(look.button_style);
        let mut renderer = Renderer::new(&x.conn, depth, metrics);
        renderer.reload_theme(look.accent_surfaces);
        let cursors = CursorManager::new(&x.conn, x.screen, scale);
        let screen = x.screen_rect();
        let monitors = x.monitors(screen);
        let engine = Engine::probe(&x, conf.composite_backend);
        let sync = FrameSync::probe(&x);
        let mut physics = PhysicsWorld::new(effective_physics_mode(look.window_physics, reduce_motion_enabled()));
        physics.set_refresh_hz(1.0 / sync.refresh().as_secs_f64());
        let desktop = x
            .get32(x.root, x.atoms._NET_CURRENT_DESKTOP, AtomEnum::CARDINAL, 1)
            .first()
            .map_or(0, |&d| d.min(conf.workspaces - 1));
        Self {
            desktops: conf.workspaces,
            x, conf, renderer, cursors, screen, monitors, desktop,
            clients: HashMap::new(), frames: HashMap::new(),
            list: Vec::new(), raised: Vec::new(), stacked: Vec::new(), mru: Vec::new(),
            focus: None, showing_desktop: false, hover: None, pressed: None, drag: None,
            queue: VecDeque::new(), struts: Vec::new(),
            engine, vendor_gpu: crate::config::vendor_gpu_driver_loaded(std::path::Path::new("/")),
            sync, recheck: HashSet::new(), grips: HashMap::new(),
            memory: Memory::load(memory::path()),
            keys: Keys::default(), raw: None, menu: None, preview: Preview::default(),
            top_bar: TopSnapBar::default(), flyout: None, power_zones: PowerZonesOverlay::default(),
            max_hover_due: None, flyout_leave_due: None, glued: Vec::new(),
            drag_areas: Vec::new(),
            shell_popups: HashMap::new(), focused_dock: None,
            app_starting_until: None,
            hung_dialogs: HungDialogs::default(),
            fullscreen_active: None,
            shutdown_dialog_at: None,
            physics,
            look,
            reload_requested: false,
            motion: false,
            throw: None,
            pointer_track: DragVelocity::default(),
            motion_ids: Vec::new(),
            settled_ids: Vec::new(),
            opening: HashMap::new(),
            shm_idle_at: None,
        }
    }

    // -----------------------------------------------------------------------------------------
    // Start and end
    // -----------------------------------------------------------------------------------------

    /// Publish root properties and adopt every window that is already there.
    pub fn start(&mut self) {
        self.x.publish_identity();
        self.x.publish_desktops(self.desktops, self.desktop);
        self.x.watch_monitors();
        self.cursors.set_root_arrow(&self.x.conn);
        self.publish_workarea();
        // The previous WM left this; our own focus choice replaces it below.
        let old_active = self
            .x
            .get32(self.x.root, self.x.atoms._NET_ACTIVE_WINDOW, AtomEnum::WINDOW, 1)
            .first()
            .copied();
        let focused = self.x.conn.get_input_focus().ok().and_then(|c| c.reply().ok()).map(|r| r.focus);

        let tree = self.x.conn.query_tree(self.x.root).ok().and_then(|c| c.reply().ok());
        let children = tree.map(|t| t.children).unwrap_or_default();
        let (wanted, other): (Vec<Window>, Vec<Window>) = children.into_iter().partition(|&w| self.adoptable(w));
        for w in other {
            self.watch_unmanaged(w);
            self.popup_mapped(w);
        }
        self.x.place_ceiling(wanted.last().copied());
        for w in wanted {
            self.manage(w, true);
        }
        self.sync_visibility();
        self.update_fullscreen_active();
        self.restack();
        let pick = [focused, old_active].into_iter().flatten().find(|w| {
            self.clients.get(w).is_some_and(|c| c.shown && c.focusable())
        });
        match pick {
            Some(w) => self.set_focus(Some(w)),
            None => self.focus_next(None),
        }
        self.apply_inputs(true, true);
    }

    /// Bring key grabs and the raw input watcher in line with the settings.
    fn apply_inputs(&mut self, keys: bool, raw: bool) {
        let (conn, root) = (&self.x.conn, self.x.root);
        if keys && self.conf.key_bindings {
            self.keys.grab(conn, root);
        } else if keys {
            self.keys.release(conn, root);
        }
        if raw {
            if let Some(w) = self.raw.take() {
                w.stop(conn, root);
            }
            if xi2::needed(self.conf.raw_input_hooks) {
                self.raw = Watcher::start(conn, root);
            }
        }
    }

    /// The keyboard layout changed: the same keys may have other codes now.
    pub fn keymap_changed(&mut self) {
        if let Some(w) = self.raw.as_mut() {
            w.keymap_changed(&self.x.conn);
        }
        if self.conf.key_bindings {
            self.keys.grab(&self.x.conn, self.x.root);
        }
    }

    fn adoptable(&self, w: Window) -> bool {
        let c = &self.x.conn;
        let attrs = c.get_window_attributes(w).ok().and_then(|c| c.reply().ok());
        attrs.is_some_and(|a| {
            !a.override_redirect
                && a.class != WindowClass::INPUT_ONLY
                && (a.map_state != MapState::UNMAPPED || self.x.read_wm_state(w) == Some(WM_STATE_ICONIC))
        })
    }

    /// Give every client back to the root, mapped and in its stacking slot, and drop the claim to be
    /// the window manager. The check window (selection owner) goes last: it is the signal for the next
    /// WM that everything is released.
    pub fn shutdown(&mut self) {
        self.end_drag();
        self.close_flyout();
        self.hung_dialogs.shutdown();
        let active = self.focus.take();
        for w in self.stacked.clone() {
            self.unmanage(w, Leave::Release);
        }
        for w in self.list.clone() {
            self.unmanage(w, Leave::Release);
        }
        self.memory.flush();
        self.keys.release(&self.x.conn, self.x.root);
        if let Some(w) = self.raw.take() {
            w.stop(&self.x.conn, self.x.root);
        }
        self.renderer.idle(&self.x.conn);
        self.cursors.release(&self.x.conn);
        self.x.retract_identity();
        self.fullscreen_active = Some(false);
        self.x.set_cardinals(self.x.root, self.x.atoms._NFUA_FULLSCREEN_ACTIVE, &[0]);
        let c = &self.x.conn;
        let _ = c.set_input_focus(InputFocus::POINTER_ROOT, active.unwrap_or(InputFocus::POINTER_ROOT.into()), CURRENT_TIME);
        let _ = c.change_window_attributes(
            self.x.root,
            &ChangeWindowAttributesAux::new().event_mask(EventMask::NO_EVENT),
        );
        let _ = c.destroy_window(self.x.check);
        self.sync.release_all(&self.x);
        let _ = c.sync();
    }

    // -----------------------------------------------------------------------------------------
    // Manage / unmanage
    // -----------------------------------------------------------------------------------------

    /// Take over `win`. `adopt` is set for windows found at startup.
    pub fn manage(&mut self, win: Window, adopt: bool) {
        if self.clients.contains_key(&win) {
            return;
        }
        let c = &self.x.conn;
        // Select first, then read: no property change can slip between the two.
        let _ = c.change_window_attributes(
            win,
            &ChangeWindowAttributesAux::new().event_mask(EventMask::PROPERTY_CHANGE | EventMask::FOCUS_CHANGE),
        );
        let (Some(attrs), Some(geo)) = (
            c.get_window_attributes(win).ok().and_then(|c| c.reply().ok()),
            c.get_geometry(win).ok().and_then(|c| c.reply().ok()),
        ) else {
            return; // already gone
        };
        if attrs.override_redirect || attrs.class == WindowClass::INPUT_ONLY {
            let _ = c.map_window(win);
            return;
        }

        let x = &self.x;
        let transient_for = x.read_transient(win);
        let kind = x.read_kind(win, transient_for.is_some());
        let (input, urgent, iconic) = x.read_wm_hints(win);
        let (instance, class) = x.read_class(win);
        let mut state = State::from_atoms(
            &x.atoms,
            &x.get32(win, x.atoms._NET_WM_STATE, AtomEnum::ATOM, 64),
        );
        state.hidden = if adopt { x.read_wm_state(win) == Some(WM_STATE_ICONIC) } else { iconic };
        state.hidden &= !kind.is_shell();
        state.attention |= urgent;
        let parent_desktop = transient_for.and_then(|p| self.clients.get(&p)).map(|p| p.desktop);
        let desktop = if kind.is_shell() {
            None
        } else {
            x.read_desktop(win)
                .or(parent_desktop)
                .unwrap_or(Some(self.desktop))
                .map(|d| d.min(self.desktops - 1))
        };
        let mut client = Client {
            win, frame: x11rb::NONE, title: x11rb::NONE, grip: x11rb::NONE, grip_at: None,
            kind, state,
            motif: x.read_motif(win),
            hints: x.read_size_hints(win),
            protocols: x.read_protocols(win),
            input,
            name: x.read_title(win),
            listed: self.conf.wants_composite(&instance, &class),
            counters: x.read_counters(win),
            bypass: x.read_bypass(win),
            redirect: None,
            icon: None,
            life: Life::Fine,
            snap: None,
            tile: None,
            instance, class, transient_for, desktop,
            strut: x.read_strut(win, self.screen),
            float: Rect::new(geo.x.into(), geo.y.into(), geo.width.into(), geo.height.into()),
            outer: Rect::default(),
            extents: Extents::NONE,
            orig_border: geo.border_width,
            shown: false,
            client_mapped: attrs.map_state != MapState::UNMAPPED,
            ignore_unmaps: 0,
            grabbed: false, shaped: false, painted: None, rounding: Rounding::default(),
            unpainted: x11rb::NONE,
        };
        if !client.can_maximize() {
            client.state.max_h = false;
            client.state.max_v = false;
        }
        if kind.framed() {
            client.icon = x.read_icon(win, self.renderer.metrics.icon as u32).map(Arc::new);
        }
        match self.adopted_snap(&client).filter(|_| adopt) {
            Some((float, zone)) => {
                client.float = float;
                client.snap = Some(zone);
                client.tile = Some(TilePlacement::from_zone(zone));
            }
            None => client.float = self.initial_geometry(&client, adopt),
        }
        if self.frame_client(&mut client).is_err() {
            // Died meanwhile, or the server refused the reparent: leave the window unmanaged but usable.
            let _ = self.x.conn.destroy_window(client.frame);
            let _ = self.x.conn.destroy_window(client.grip);
            let _ = self.x.conn.map_window(win);
            return;
        }

        // Windows found at startup have long drawn themselves; a new one has not yet.
        if !adopt && self.engine.has_damage() {
            client.unpainted = self.x.conn.generate_id().unwrap_or(x11rb::NONE);
            let made = damage::create(&self.x.conn, client.unpainted, win, ReportLevel::NON_EMPTY);
            if made.is_err() {
                client.unpainted = x11rb::NONE;
            }
        }
        self.frames.insert(client.frame, win);
        self.grips.insert(client.grip, win);
        self.list.push(win);
        self.raised.push(win);
        self.clients.insert(win, client);
        self.watch_children(win);
        self.watch_frames(win);
        self.read_shape(win);
        self.apply_geometry(win, true);
        self.write_state(win);
        self.write_desktop(win);
        self.write_allowed_actions(win);
        self.update_client_list();
        self.update_struts();
        self.update_grab(win);
        if adopt {
            return; // start() finishes the whole batch at once
        }
        if !self.clients[&win].kind.is_shell() {
            self.clear_app_starting();
        }

        // A dialog must never map invisibly: bring back the minimized window(s) it belongs to, so
        // it shows directly above its parent. Unknown / unmanaged parents need nothing: the dialog
        // stacks as a top-level window on the current desktop.
        if !self.clients[&win].state.hidden {
            for p in hidden_ancestors(&self.clients, win) {
                self.set_state(p, |s| s.hidden = false);
            }
        }
        let c = &self.clients[&win];
        let ancestors = self.ancestors(win);
        // The dialog of the window in use takes the focus even without a user time (file choosers).
        let parent_active = self.focus.is_some_and(|f| ancestors.contains(&f));
        let wants_focus = c.kind.takes_focus_on_map()
            && c.focusable()
            && !c.state.hidden
            && c.on_desktop(self.desktop)
            && (parent_active || self.x.read_user_time(win) != Some(0));
        // A dialog whose parent the WM does not know (gone, never mapped) has nothing to ride on:
        // it stays on top of the stack even without the focus, never hidden behind the active window.
        let orphan_dialog = c.transient_for.is_some() && ancestors.is_empty();
        if wants_focus {
            self.showing_desktop(false);
        } else if c.kind.takes_focus_on_map() && !orphan_dialog {
            self.lower_below_focus(win);
        }
        self.restack();
        self.sync_visibility();
        self.update_fullscreen_active();
        if wants_focus {
            self.set_focus(Some(win));
        }
        // Only candidates for redirection can get the pop-in; everybody else simply appears.
        let c = &self.clients[&win];
        if self.physics.enabled() && self.may_glide(c) && (c.listed || !c.counters.is_empty()) {
            self.opening.insert(win, Instant::now());
        }
    }

    /// A window that must not steal the focus must not cover the focused one either.
    fn lower_below_focus(&mut self, win: Window) {
        if let Some(at) = self.focus.and_then(|f| self.raised.iter().position(|&w| w == f)) {
            self.raised.retain(|&w| w != win);
            self.raised.insert(at, win);
        }
    }

    /// Create the frame and move the client into it.
    fn frame_client(&self, c: &mut Client) -> Result<(), Box<dyn std::error::Error>> {
        let conn = &self.x.conn;
        c.frame = conn.generate_id()?;
        c.title = conn.generate_id()?;
        c.grip = conn.generate_id()?;
        let pointer = EventMask::BUTTON_PRESS | EventMask::BUTTON_RELEASE | EventMask::POINTER_MOTION;
        conn.create_window(
            0, c.grip, self.x.root, -10, -10, 1, 1, 0, WindowClass::INPUT_ONLY, x11rb::COPY_FROM_PARENT,
            &CreateWindowAux::new().override_redirect(1).event_mask(pointer),
        )?;
        let mask = EventMask::SUBSTRUCTURE_REDIRECT
            | EventMask::SUBSTRUCTURE_NOTIFY
            | pointer
            | EventMask::ENTER_WINDOW
            | EventMask::LEAVE_WINDOW;
        conn.create_window(
            x11rb::COPY_DEPTH_FROM_PARENT, c.frame, self.x.root, -10, -10, 1, 1, 0,
            WindowClass::INPUT_OUTPUT, x11rb::COPY_FROM_PARENT,
            &CreateWindowAux::new()
                .override_redirect(1)
                .background_pixmap(BackPixmap::NONE)
                .bit_gravity(Gravity::NORTH_WEST)
                .event_mask(mask),
        )?;
        conn.create_window(
            x11rb::COPY_DEPTH_FROM_PARENT, c.title, c.frame, 0, 0, 1, 1, 0,
            WindowClass::INPUT_OUTPUT, x11rb::COPY_FROM_PARENT,
            &CreateWindowAux::new().bit_gravity(Gravity::NORTH_WEST),
        )?;
        if self.conf.alt_drag && !c.kind.is_shell() {
            // On the frame, an ancestor of the client: wins over the client's own click grabs.
            // Synchronous, so a press the WM does not want goes back to the client untouched.
            let mask = EventMask::BUTTON_PRESS | EventMask::BUTTON_RELEASE | EventMask::POINTER_MOTION;
            for m in alt_drag_modifiers() {
                let _ = conn.grab_button(
                    false, c.frame, mask, GrabMode::SYNC, GrabMode::ASYNC, x11rb::NONE, x11rb::NONE,
                    ButtonIndex::M1, m,
                );
            }
        }
        // If the WM ever dies, the server itself hands every client in the save-set back to the root.
        conn.change_save_set(SetMode::INSERT, c.win)?;
        conn.configure_window(c.win, &ConfigureWindowAux::new().border_width(0))?;
        conn.reparent_window(c.win, c.frame, 0, 0)?.check()?;
        Ok(())
    }

    pub fn unmanage(&mut self, win: Window, how: Leave) {
        self.physics.cancel(win);
        self.opening.remove(&win);
        self.remember(win);
        self.drop_redirect(win);
        self.hung_dialogs.dismiss(win);
        let Some(c) = self.clients.remove(&win) else { return };
        if self.drag.is_some_and(|d| d.win == win) || self.glued.iter().any(|p| p.win == win) {
            self.end_drag();
        }
        if self.flyout.as_ref().is_some_and(|f| f.target == win) {
            self.close_flyout();
        }
        if self.max_hover_due.is_some_and(|(w, _)| w == win) {
            self.max_hover_due = None;
        }
        self.frames.remove(&c.frame);
        self.grips.remove(&c.grip);
        self.recheck.remove(&win);
        for l in [&mut self.list, &mut self.raised, &mut self.stacked, &mut self.mru] {
            l.retain(|&w| w != win);
        }
        self.hover = self.hover.filter(|h| h.0 != win);
        self.pressed = self.pressed.filter(|h| h.0 != win);

        let conn = &self.x.conn;
        let a = &self.x.atoms;
        if how != Leave::Gone {
            if c.unpainted != x11rb::NONE {
                let _ = damage::destroy(conn, c.unpainted);
            }
            let _ = conn.change_window_attributes(
                win,
                &ChangeWindowAttributesAux::new().event_mask(EventMask::NO_EVENT),
            );
            let _ = shape::select_input(conn, win, false);
            let _ = conn.ungrab_button(ButtonIndex::ANY, win, ModMask::ANY);
            let (x, y) = client_origin_without_frame(c.outer.x, c.outer.y, c.hints.gravity, c.extents);
            let _ = conn.reparent_window(win, self.x.root, x as i16, y as i16);
            // Same stacking slot as the frame, so popups stay above and the order survives.
            let _ = conn.configure_window(
                win,
                &ConfigureWindowAux::new()
                    .border_width(u32::from(c.orig_border))
                    .sibling(c.frame)
                    .stack_mode(StackMode::BELOW),
            );
            let _ = conn.delete_property(win, a._NET_FRAME_EXTENTS);
            let _ = conn.delete_property(win, a._NET_WM_ALLOWED_ACTIONS);
            if how == Leave::Release {
                let _ = conn.map_window(win);
            } else {
                for p in [a._NET_WM_STATE, a._NET_WM_DESKTOP, a._NFUA_WM_RESTORE, a._NFUA_WM_SNAP] {
                    let _ = conn.delete_property(win, p);
                }
                self.write_wm_state(win, WM_STATE_WITHDRAWN);
            }
            let _ = conn.change_save_set(SetMode::DELETE, win);
        }
        let _ = conn.destroy_window(c.frame);
        let _ = conn.destroy_window(c.grip);
        if how == Leave::Release {
            return;
        }
        self.sync.forget(&self.x.conn, win);

        self.update_client_list();
        if c.strut.is_some() {
            self.update_struts();
        }
        if self.focus == Some(win) {
            self.focus = None;
            self.focus_next(c.transient_for);
        }
        self.update_fullscreen_active();
        self.restack();
    }

    /// Starting geometry: frame origin plus client size.
    fn initial_geometry(&self, c: &Client, adopt: bool) -> Rect {
        let m = &self.renderer.metrics;
        let e = m.extents(c.decorated(), c.state.maximized());
        let mut r = c.float;
        let covering = c.state.fullscreen || c.state.max_h || c.state.max_v;
        if covering {
            if let Some(r) = self.read_restore(c.win).first() {
                return *r;
            }
        }
        let parent = c.transient_for.and_then(|p| self.clients.get(&p));
        let placed_by_client = adopt || c.hints.positioned || !c.kind.framed();
        if placed_by_client {
            (r.x, r.y) = frame_origin(r.x, r.y, c.hints.gravity, e);
        }
        if !c.kind.framed() {
            if c.kind == WinType::Splash && !c.hints.positioned && !adopt {
                return centred(r.w, r.h, self.workarea_at_pointer());
            }
            return r;
        }
        if let Some(r) = self.recall(c).filter(|_| !adopt) {
            return r;
        }
        let (ow, oh) = e.outer_size(r.w, r.h);
        let area = match (placed_by_client, parent) {
            (true, _) => self.workarea_of(Rect::new(r.x, r.y, ow, oh)),
            (false, Some(p)) => self.workarea_of(p.outer),
            (false, None) => self.workarea_at_pointer(),
        };
        // A client that already covers the screen (adopted maximized, borderless game) has no useful
        // floating size of its own to go back to.
        if covering && c.can_resize() && r.w >= area.w * 9 / 10 && r.h >= area.h * 9 / 10 {
            let (w, h) = e.inner_size(area.w * 3 / 4, area.h * 3 / 4);
            let o = centred(area.w * 3 / 4, area.h * 3 / 4, area);
            return Rect::new(o.x, o.y, w, h);
        }
        if c.decorated() && c.can_resize() && !adopt {
            let (w, h) = e.inner_size(ow.min(area.w), oh.min(area.h));
            (r.w, r.h) = c.hints.constrain(w, h, true);
        }
        let (ow, oh) = e.outer_size(r.w, r.h);
        let mut o = Rect::new(r.x, r.y, ow, oh);
        if !placed_by_client {
            o = match parent {
                Some(p) => clamp_into(centred(ow, oh, p.outer), area),
                None => self.cascade(clamp_into(centred(ow, oh, area), area), area, c.desktop),
            };
        } else {
            if c.decorated() && (self.monitors.iter().all(|m| m.overlap(o) == 0) || (o.y < area.y && !adopt)) {
                o = clamp_into(o, area);
            }
            // Programs that restore their own last spot (`USPosition`/`PPosition`) would open every
            // new instance exactly on top of the previous one.
            if !adopt && !covering && c.memorable() {
                o = self.cascade(o, area, c.desktop);
            }
        }
        Rect::new(o.x, o.y, r.w, r.h)
    }

    /// `_NFUA_WM_RESTORE`: the floating geometry, then for a snapped window the frame it had and the zone.
    fn read_restore(&self, win: Window) -> Vec<Rect> {
        let v = self.x.get32(win, self.x.atoms._NFUA_WM_RESTORE, AtomEnum::CARDINAL, 8);
        v.as_chunks::<4>()
            .0
            .iter()
            .map(|r| Rect::new(r[0] as i32, r[1] as i32, (r[2] as i32).max(1), (r[3] as i32).max(1)))
            .collect()
    }

    /// Snap zone left by a previous run, unless the window was moved since.
    fn adopted_snap(&self, c: &Client) -> Option<(Rect, Zone)> {
        let &[float, was] = self.read_restore(c.win).as_slice() else { return None };
        let code = self.x.get32(c.win, self.x.atoms._NFUA_WM_SNAP, AtomEnum::CARDINAL, 1);
        let zone = Zone::from_code(*code.first()?)?;
        let e = self.renderer.metrics.extents(c.decorated(), false);
        let (x, y) = frame_origin(c.float.x, c.float.y, c.hints.gravity, e);
        let (w, h) = e.outer_size(c.float.w, c.float.h);
        (c.can_snap() && Rect::new(x, y, w, h) == was).then_some((float, zone))
    }

    /// Geometry this class had when it was last closed, fitted to its monitor as it is now.
    fn recall(&self, c: &Client) -> Option<Rect> {
        if !self.conf.window_memory || c.hints.user_position || !c.memorable() {
            return None;
        }
        // A borderless window that fills its monitor (a game) knows what it wants.
        if !c.wants_frame() && self.monitors.iter().any(|m| c.float.w >= m.w && c.float.h >= m.h) {
            return None;
        }
        let saved = self.memory.get(&memory::key(&c.instance, &c.class, c.wants_frame())?)?;
        let e = self.renderer.metrics.extents(c.decorated(), false);
        let size = if c.can_resize() && !c.hints.user_size { saved } else { c.float };
        let (ow, oh) = e.outer_size(size.w, size.h);
        let area = self.workarea_of(Rect::new(saved.x, saved.y, ow, oh));
        let mut r = memory::fit(Rect::new(saved.x, saved.y, size.w, size.h), e, area);
        if c.can_resize() {
            (r.w, r.h) = c.hints.constrain(r.w, r.h, true);
        } else {
            (r.w, r.h) = (size.w, size.h);
        }
        let (ow, oh) = e.outer_size(r.w, r.h);
        // A second window of the same program steps aside instead of hiding the first.
        let o = self.cascade(Rect::new(r.x, r.y, ow, oh), area, c.desktop);
        Some(Rect::new(o.x, o.y, r.w, r.h))
    }

    /// Note the geometry of a main window while it is neither maximized, fullscreen nor snapped.
    pub fn remember(&mut self, win: Window) {
        let Some(c) = self.clients.get(&win) else { return };
        if !self.conf.window_memory || !c.memorable() || !c.is_normal() || self.covers_monitor(c) {
            return;
        }
        if let Some(k) = memory::key(&c.instance, &c.class, c.wants_frame()) {
            self.memory.remember(&k, c.float, Instant::now());
        }
    }

    /// Step down-right while another floating window on `desktop` already starts at (nearly) the
    /// same spot, so every new window of a program shows its own title bar and left edge.
    fn cascade(&self, first: Rect, area: Rect, desktop: Option<u32>) -> Rect {
        let d = desktop.unwrap_or(self.desktop);
        let taken: Vec<(i32, i32)> = self
            .clients
            .values()
            .filter(|c| c.kind.framed() && c.is_normal() && !c.state.hidden && c.on_desktop(d))
            .map(|c| (c.outer.x, c.outer.y))
            .collect();
        let m = &self.renderer.metrics;
        geom::cascade_slot(first, area, m.title, m.px(CASCADE_NEAR_LPX), &taken)
    }

    // -----------------------------------------------------------------------------------------
    // Monitors, struts, workarea
    // -----------------------------------------------------------------------------------------

    pub fn monitor_of(&self, outer: Rect) -> usize {
        geom::monitor_for(&self.monitors, outer)
    }

    pub fn workarea_of(&self, outer: Rect) -> Rect {
        self.workarea_in(self.monitors[self.monitor_of(outer)])
    }

    /// What the docks leave of `monitor`.
    fn workarea_in(&self, monitor: Rect) -> Rect {
        geom::workarea(monitor, &self.struts, self.screen.w, self.screen.h)
    }

    fn workarea_at_pointer(&self) -> Rect {
        let p = self.x.conn.query_pointer(self.x.root).ok().and_then(|c| c.reply().ok());
        let (px, py) = p.map_or((0, 0), |p| (i32::from(p.root_x), i32::from(p.root_y)));
        self.workarea_of(Rect::new(px, py, 1, 1))
    }

    /// Whole-desktop workarea as published in `_NET_WORKAREA`.
    pub fn workarea(&self) -> Rect {
        geom::workarea(self.screen, &self.struts, self.screen.w, self.screen.h)
    }

    fn publish_workarea(&self) {
        self.x.publish_geometry(self.screen, self.workarea(), self.desktops);
    }

    /// Recollect struts; re-fit maximized windows when they changed.
    pub fn update_struts(&mut self) {
        let now: Vec<Strut> = self
            .list
            .iter()
            .filter_map(|w| self.clients.get(w))
            .filter(|c| !c.state.hidden)
            .filter_map(|c| c.strut)
            .collect();
        if now != self.struts {
            self.struts = now;
            self.publish_workarea();
            self.refit_all();
        }
    }

    fn refit_all(&mut self) {
        for w in self.list.clone() {
            self.apply_geometry(w, false);
        }
    }

    /// RandR or root size change.
    pub fn screen_changed(&mut self) {
        self.sync.set_refresh(framesync::refresh_interval(&self.x));
        self.physics.set_refresh_hz(1.0 / self.sync.refresh().as_secs_f64());
        let screen = self.x.screen_rect();
        let monitors = self.x.monitors(screen);
        if screen == self.screen && monitors == self.monitors {
            return;
        }
        self.screen = screen;
        self.monitors = monitors;
        self.physics.clear_bounds();
        for w in self.list.clone() {
            let strut = self.x.read_strut(w, screen);
            let Some(c) = self.clients.get_mut(&w) else { continue };
            c.strut = strut;
        }
        self.struts.clear();
        self.update_struts();
        self.publish_workarea();
        // Bring floating windows of a vanished monitor back.
        for w in self.list.clone() {
            let c = &self.clients[&w];
            if c.decorated() && self.monitors.iter().all(|m| m.overlap(c.outer) == 0) {
                let o = clamp_into(c.outer, self.workarea_of(c.outer));
                if let Some(c) = self.clients.get_mut(&w) {
                    (c.float.x, c.float.y) = (o.x, o.y);
                }
            }
        }
        self.refit_all();
        for w in self.list.clone() {
            self.update_grip(w);
        }
        self.update_fullscreen_active();
        self.restack();
    }

    // -----------------------------------------------------------------------------------------
    // Geometry
    // -----------------------------------------------------------------------------------------

    /// Outer frame rectangle and extents that the current state asks for.
    fn target(&self, c: &Client) -> (Rect, Extents) {
        let e = self.renderer.metrics.extents(c.decorated(), c.state.maximized());
        let (w, h) = e.outer_size(c.float.w, c.float.h);
        let mut r = Rect::new(c.float.x, c.float.y, w, h);
        if c.state.fullscreen {
            return (self.monitors[self.monitor_of(r)], Extents::NONE);
        }
        if c.state.max_h || c.state.max_v {
            let wa = self.workarea_of(r);
            if c.state.max_h {
                (r.x, r.w) = (wa.x, wa.w);
            }
            if c.state.max_v {
                (r.y, r.h) = (wa.y, wa.h);
            }
        } else if let Some(tp) = c.tile {
            r = tp.tile.fit(self.workarea_of(r), self.snap_gap_px(), &c.hints, e);
        } else if let Some(zone) = c.snap {
            let gap = self.snap_gap_px();
            r = if gap > 0 {
                TileRect::from_zone(zone).fit(self.workarea_of(r), gap, &c.hints, e)
            } else {
                zone.fit(self.workarea_of(r), &c.hints, e)
            };
        }
        (r, e)
    }

    /// Bring the server in line with [`Self::target`]. `force` also re-sends unchanged values.
    pub fn apply_geometry(&mut self, win: Window, force: bool) {
        let Some(c) = self.clients.get(&win) else { return };
        let (goal, e) = self.target(c);
        let (old, old_e) = (c.outer, c.extents);
        let (frame, title) = (c.frame, c.title);
        let outer = self.motion_frame(win, goal).unwrap_or(goal);
        let gliding = self.physics.contains(win);
        let moved = force || (outer.x, outer.y) != (old.x, old.y);
        let resized = force || (outer.w, outer.h) != (old.w, old.h) || e != old_e;
        let redecorated = force || (e == Extents::NONE) != (old_e == Extents::NONE);
        if !moved && !resized {
            return;
        }
        if resized && e.inner_size(outer.w, outer.h) != old_e.inner_size(old.w, old.h) {
            self.announce_resize(win);
        }
        let blank = self.clients.get(&win).is_some_and(|c| {
            stale_pixels_would_move(c, (old.x + old_e.left, old.y + old_e.top), (outer.x + e.left, outer.y + e.top))
        });
        if blank {
            self.blank_unpainted(win);
        }
        let conn = &self.x.conn;
        let frame_aux = ConfigureWindowAux::new()
            .x(outer.x)
            .y(outer.y)
            .width(outer.w.max(1) as u32)
            .height(outer.h.max(1) as u32);
        if resized {
            let (cw, ch) = e.inner_size(outer.w, outer.h);
            let client_aux =
                ConfigureWindowAux::new().x(e.left).y(e.top).width(cw as u32).height(ch as u32);
            // Growing: client first, so the frame background never shows where content belongs.
            let grow = outer.w >= old.w && outer.h >= old.h;
            if grow {
                let _ = conn.configure_window(win, &client_aux);
                let _ = conn.configure_window(frame, &frame_aux);
            } else {
                let _ = conn.configure_window(frame, &frame_aux);
                let _ = conn.configure_window(win, &client_aux);
            }
            if e != Extents::NONE {
                let (tx, ty, tw, th) = self.renderer.metrics.title_rect(outer.w, e);
                let aux = ConfigureWindowAux::new().x(tx).y(ty).width(tw as u32).height(th as u32);
                let _ = conn.configure_window(title, &aux);
            }
        } else {
            let _ = conn.configure_window(frame, &frame_aux);
        }
        if redecorated {
            let _ = if e == Extents::NONE { conn.unmap_window(title) } else { conn.map_window(title) };
        }
        if blank {
            // Also where the window grew onto: one black picture until its first frame.
            fill_black(conn, win);
        }
        if force || e != old_e {
            let v = [e.left as u32, e.right as u32, e.top as u32, e.bottom as u32];
            self.x.set_cardinals(win, self.x.atoms._NET_FRAME_EXTENTS, &v);
        }
        let was_borderless_fs = self.clients.get(&win).is_some_and(|c| self.is_borderless_fullscreen(c));
        if let Some(c) = self.clients.get_mut(&win) {
            c.outer = outer;
            c.extents = e;
            let inner = c.inner_in_frame();
            // A pure move keeps the client's place inside the frame: the back window stays as it is.
            if let Some(r) = c.redirect.as_mut().filter(|_| resized) {
                r.placed(&self.x.conn, inner, Instant::now());
            }
            // Looking again asks the server about every child (round trips): never on each tick of a
            // move or resize the user drags, end_drag does it once.
            // A glide asks once, when it comes to rest (see `motion_done`).
            let user_resizing = self.drag.is_some_and(|d| {
                d.began
                    && matches!(d.op, DragOp::Resize(_))
                    && (d.win == win || self.glued.iter().any(|p| p.win == win))
            });
            let candidate = (c.listed || !c.counters.is_empty()) && !gliding && !user_resizing;
            if candidate && (resized || !user_moving(self.drag.as_ref(), win)) {
                self.recheck.insert(win);
            }
            if c.is_snapped() && !gliding {
                self.write_restore(win);
            }
        }
        let now_borderless_fs = self.clients.get(&win).is_some_and(|c| self.is_borderless_fullscreen(c));
        if was_borderless_fs != now_borderless_fs {
            self.update_fullscreen_active();
            self.restack();
        }
        self.update_grip(win);
        if resized {
            self.update_title(win);
        }
        // Also without a size change: snapping or maximizing may keep the size and still square it.
        self.update_shape(win);
        if redecorated {
            self.update_border(win);
        }
        self.send_configure(win);
    }

    /// Synthetic ConfigureNotify with root coordinates (ICCCM 4.1.5).
    pub fn send_configure(&self, win: Window) {
        let Some(c) = self.clients.get(&win) else { return };
        let r = c.inner();
        let ev = ConfigureNotifyEvent {
            response_type: CONFIGURE_NOTIFY_EVENT,
            sequence: 0,
            event: win,
            window: win,
            above_sibling: x11rb::NONE,
            x: r.x as i16,
            y: r.y as i16,
            width: r.w as u16,
            height: r.h as u16,
            border_width: 0,
            override_redirect: false,
        };
        let _ = self.x.conn.send_event(false, win, EventMask::STRUCTURE_NOTIFY, ev);
    }

    /// The client drew its first picture: from now on the server may carry its contents along.
    pub fn client_painted(&mut self, win: Window, watch: u32) -> bool {
        let Some(c) = self.clients.get_mut(&win).filter(|c| c.unpainted == watch && watch != x11rb::NONE) else {
            return false;
        };
        c.unpainted = x11rb::NONE;
        let _ = damage::destroy(&self.x.conn, watch);
        true
    }

    /// Replace the stale screen copy of a client that never drew by black, before it gets moved.
    fn blank_unpainted(&mut self, win: Window) {
        let Some(c) = self.clients.get_mut(&win) else { return };
        let watch = std::mem::replace(&mut c.unpainted, x11rb::NONE);
        let _ = damage::destroy(&self.x.conn, watch);
        fill_black(&self.x.conn, win);
    }

    /// Move / resize on behalf of the client or a pager. Axes owned by maximize or fullscreen are kept.
    pub fn request_geometry(&mut self, win: Window, req: GeomRequest) {
        let Some(c) = self.clients.get(&win) else { return };
        let e = self.renderer.metrics.extents(c.decorated(), c.state.maximized());
        let gravity = req.gravity.unwrap_or(c.hints.gravity);
        let s = c.state;
        // The user's tools take a window out of its snap zone, the client itself does not.
        let unsnap = req.constrain && c.is_snapped() && !s.fullscreen;
        let mut f = if unsnap { Rect { x: c.outer.x, y: c.outer.y, ..c.inner() } } else { c.float };
        let held = s.fullscreen || (c.is_snapped() && !unsnap);
        let (free_x, free_y) = (!held && !s.max_h, !held && !s.max_v);
        // While the user drags the window, its own position requests (games that keep re-asserting
        // where they think they are) must not yank it back: the pointer wins.
        let placed = !user_moving(self.drag.as_ref(), win);
        let pos = |v: Option<i32>| v.unwrap_or(0).clamp(-geom::MAX_DIM, geom::MAX_DIM);
        let (fx, fy) = frame_origin(pos(req.x), pos(req.y), gravity, e);
        if let (Some(_), true) = (req.x, free_x && placed) {
            f.x = fx;
        }
        if let (Some(_), true) = (req.y, free_y && placed) {
            f.y = fy;
        }
        if let (Some(w), true) = (req.w, free_x) {
            f.w = w.clamp(1, geom::MAX_DIM);
        }
        if let (Some(h), true) = (req.h, free_y) {
            f.h = h.clamp(1, geom::MAX_DIM);
        }
        if req.constrain {
            (f.w, f.h) = c.hints.constrain(f.w, f.h, true);
        }
        let changed = unsnap || f != c.float;
        if let Some(c) = self.clients.get_mut(&win) {
            c.float = f;
            if unsnap {
                c.snap = None;
                c.tile = None;
                self.write_restore(win);
            }
        }
        if changed {
            self.apply_geometry(win, false);
        }
        // A request that changes nothing still has to be answered.
        self.send_configure(win);
    }

    // -----------------------------------------------------------------------------------------
    // Shapes (rounded or click-through clients)
    // -----------------------------------------------------------------------------------------

    fn read_shape(&mut self, win: Window) {
        let _ = shape::select_input(&self.x.conn, win, true);
        self.refresh_shape(win);
    }

    /// Re-detect whether `win` has a custom bounding or input shape and mirror it onto the frame.
    pub fn refresh_shape(&mut self, win: Window) {
        let conn = &self.x.conn;
        let ext = shape::query_extents(conn, win).ok().and_then(|c| c.reply().ok());
        let input = shape::get_rectangles(conn, win, SK::INPUT).ok().and_then(|c| c.reply().ok());
        let geo = conn.get_geometry(win).ok().and_then(|c| c.reply().ok());
        let (Some(ext), Some(input), Some(geo)) = (ext, input, geo) else { return };
        let whole = matches!(input.rectangles.as_slice(),
            [r] if r.x <= 0 && r.y <= 0
                && i32::from(r.x) + i32::from(r.width) >= i32::from(geo.width)
                && i32::from(r.y) + i32::from(r.height) >= i32::from(geo.height));
        let shaped = ext.bounding_shaped || !whole;
        let Some(c) = self.clients.get_mut(&win) else { return };
        let was = std::mem::replace(&mut c.shaped, shaped);
        if was != shaped {
            self.update_grip(win);
        }
        let Some(c) = self.clients.get(&win) else { return };
        if was && !shaped {
            for kind in [SK::BOUNDING, SK::INPUT] {
                let _ = shape::mask(&self.x.conn, SO::SET, kind, c.frame, 0, 0, x11rb::NONE);
            }
        }
        self.update_shape(win);
    }

    fn update_shape(&mut self, win: Window) {
        let Some(c) = self.clients.get(&win) else { return };
        if !c.shaped {
            return self.update_rounding(win);
        }
        if c.rounding.applied.is_some() {
            // The client's own shape replaces the rounded one below.
            self.hide_corner_pieces(win);
        }
        let Some(c) = self.clients.get(&win) else { return };
        let (conn, e, o) = (&self.x.conn, c.extents, c.outer);
        for kind in [SK::BOUNDING, SK::INPUT] {
            let _ = shape::combine(conn, SO::SET, kind, kind, c.frame, e.left as i16, e.top as i16, win);
            if e == Extents::NONE {
                continue;
            }
            let r = |x: i32, y: i32, w: i32, h: i32| Rectangle {
                x: x as i16, y: y as i16, width: w.max(0) as u16, height: h.max(0) as u16,
            };
            let deco = [
                r(0, 0, o.w, e.top),
                r(0, 0, e.left, o.h),
                r(o.w - e.right, 0, e.right, o.h),
                r(0, o.h - e.bottom, o.w, e.bottom),
            ];
            let _ = shape::rectangles(conn, SO::UNION, kind, ClipOrdering::UNSORTED, c.frame, 0, 0, &deco);
        }
    }

    /// Size and radius the frame of `c` should be rounded with, `None` for the plain rectangle:
    /// no radius set, a client with its own shape, maximized, fullscreen or snapped / tiled.
    pub fn rounding_for(&self, c: &Client) -> Option<(i32, i32, i32)> {
        let floating = !c.is_snapped() && !c.state.max_h && !c.state.max_v && !c.state.fullscreen && !c.shaped;
        let r = self.renderer.metrics.corner_radius_for((c.outer.w, c.outer.h), c.extents, floating);
        (r > 0).then_some((c.outer.w, c.outer.h, r))
    }

    /// Bring the frame's bounding shape and corner pieces in line with [`Self::rounding_for`].
    /// Nothing is sent while it is already right (every move of a drag comes through here).
    fn update_rounding(&mut self, win: Window) {
        let Some(c) = self.clients.get(&win) else { return };
        let want = self.rounding_for(c);
        if c.rounding.applied == want {
            return;
        }
        let Some((w, h, r)) = want else {
            let _ = shape::mask(&self.x.conn, SO::SET, SK::BOUNDING, c.frame, 0, 0, x11rb::NONE);
            return self.hide_corner_pieces(win);
        };
        let rects: Vec<Rectangle> = frame::squircle_shape(w, h, r).into_iter().map(x_rect).collect();
        let (frame_win, border) = (c.frame, self.renderer.metrics.border.min(c.extents.left).max(1));
        let colour = frame::pixel(self.renderer.palette.border(c.state.focused));
        let mut pieces = c.rounding.pieces;
        let conn = &self.x.conn;
        let _ = shape::rectangles(conn, SO::SET, SK::BOUNDING, ClipOrdering::UNSORTED, frame_win, 0, 0, &rects);
        for (i, corner) in Corner::ALL.into_iter().enumerate() {
            if pieces[i] == x11rb::NONE {
                let Ok(id) = conn.generate_id() else { continue };
                let made = conn.create_window(
                    x11rb::COPY_DEPTH_FROM_PARENT, id, frame_win, 0, 0, 1, 1, 0,
                    WindowClass::INPUT_OUTPUT, x11rb::COPY_FROM_PARENT,
                    &CreateWindowAux::new().background_pixel(colour),
                );
                if made.is_err() {
                    continue;
                }
                pieces[i] = id;
            }
            let (x, y) = corner.origin(w, h, r);
            let aux = ConfigureWindowAux::new().x(x).y(y).width(r as u32).height(r as u32).stack_mode(StackMode::ABOVE);
            let _ = conn.configure_window(pieces[i], &aux);
            let band: Vec<Rectangle> = frame::squircle_corner_band(corner, r, border).into_iter().map(x_rect).collect();
            let _ = shape::rectangles(conn, SO::SET, SK::BOUNDING, ClipOrdering::UNSORTED, pieces[i], 0, 0, &band);
            let _ = conn.change_window_attributes(pieces[i], &ChangeWindowAttributesAux::new().background_pixel(colour));
            let _ = conn.map_window(pieces[i]);
            let _ = conn.clear_area(false, pieces[i], 0, 0, 0, 0);
        }
        if let Some(c) = self.clients.get_mut(&win) {
            c.rounding = Rounding { pieces, applied: want };
        }
    }

    fn hide_corner_pieces(&mut self, win: Window) {
        let Some(c) = self.clients.get_mut(&win) else { return };
        for p in c.rounding.pieces.into_iter().filter(|&p| p != x11rb::NONE) {
            let _ = self.x.conn.unmap_window(p);
        }
        c.rounding.applied = None;
    }

    // -----------------------------------------------------------------------------------------
    // Painting
    // -----------------------------------------------------------------------------------------

    pub fn update_title(&mut self, win: Window) {
        let Some(c) = self.clients.get_mut(&win).filter(|c| c.extents != Extents::NONE) else { return };
        let (_, _, w, h) = self.renderer.metrics.title_rect(c.outer.w, c.extents);
        let of = |b: Option<(Window, Button)>| b.filter(|b| b.0 == win).map(|b| b.1);
        let hung = c.life == Life::Hung;
        let look = TitleLook {
            w,
            h,
            text: frame::format_title(&c.name, hung),
            icon: c.icon.clone().filter(|_| self.look.show_icon),
            side: self.renderer.metrics.side,
            style: self.renderer.metrics.style,
            align: self.look.title_align,
            active: c.state.focused,
            hung,
            maximized: c.state.maximized(),
            buttons: buttons_of(c),
            hover: of(self.hover),
            pressed: of(self.pressed),
        };
        if c.painted.as_ref() == Some(&look) {
            return;
        }
        match self.renderer.paint(&self.x.conn, c.title, &look) {
            Ok(()) => c.painted = Some(look),
            Err(e) => debug(&e),
        }
    }

    fn update_border(&self, win: Window) {
        let Some(c) = self.clients.get(&win) else { return };
        let aux = if c.extents == Extents::NONE {
            // Nothing of the frame is ever visible: no background, no flash on map.
            ChangeWindowAttributesAux::new().background_pixmap(BackPixmap::NONE)
        } else {
            let colour = self.renderer.palette.border(c.state.focused);
            ChangeWindowAttributesAux::new().background_pixel(frame::pixel(colour))
        };
        let _ = self.x.conn.change_window_attributes(c.frame, &aux);
        if c.extents != Extents::NONE {
            let _ = self.x.conn.clear_area(false, c.frame, 0, 0, 0, 0);
        }
        if c.rounding.applied.is_some() {
            let colour = frame::pixel(self.renderer.palette.border(c.state.focused));
            let aux = ChangeWindowAttributesAux::new().background_pixel(colour);
            for p in c.rounding.pieces.into_iter().filter(|&p| p != x11rb::NONE) {
                let _ = self.x.conn.change_window_attributes(p, &aux);
                let _ = self.x.conn.clear_area(false, p, 0, 0, 0, 0);
            }
        }
    }

    /// Theme, font or title height changed.
    pub fn repaint_all(&mut self) {
        for w in self.list.clone() {
            if let Some(c) = self.clients.get_mut(&w) {
                c.painted = None;
            }
            self.update_title(w);
            self.update_border(w);
        }
    }

    pub fn set_hover(&mut self, now: Option<(Window, Button)>) {
        if self.hover == now {
            return;
        }
        let old = std::mem::replace(&mut self.hover, now);
        for (w, _) in old.into_iter().chain(now) {
            self.update_title(w);
        }
        match now {
            Some((w, Button::Maximize))
                if self.conf.edge_snap
                    && self.conf.snap_layouts_hover
                    && self.drag.is_none()
                    && self.pressed.is_none()
                    && self.clients.get(&w).is_some_and(Client::can_snap) =>
            {
                self.flyout_leave_due = None;
                if self.flyout.as_ref().is_none_or(|f| f.target != w) {
                    self.max_hover_due = Some((w, Instant::now() + MAX_HOVER_DELAY));
                }
            }
            _ => {
                self.max_hover_due = None;
                if self.flyout.as_ref().is_some_and(|f| !f.keyboard_mode) {
                    self.flyout_leave_due = Some(Instant::now() + FLYOUT_LEAVE_GRACE);
                }
            }
        }
    }

    // -----------------------------------------------------------------------------------------
    // Stacking
    // -----------------------------------------------------------------------------------------

    fn ancestors(&self, win: Window) -> Vec<Window> {
        transient_ancestors(&self.clients, win)
    }

    /// A fullscreen window covers docks unless another window or the shell is being used on the same
    /// monitor.
    fn fullscreen_on_top(&self, c: &Client) -> bool {
        let here = self.monitor_of(c.outer);
        let dock = self.focused_dock.and_then(|d| self.clients.get(&d)).map(|d| d.outer);
        if self.shell_popups.values().copied().chain(dock).any(|r| self.monitor_of(r) == here) {
            return false;
        }
        // With nothing but the wallpaper in focus the window raised last counts as the one in use.
        let used = self.focus.and_then(|f| self.clients.get(&f)).filter(|f| !f.kind.is_shell()).or_else(|| {
            self.raised.iter().rev().filter_map(|w| self.clients.get(w)).find(|o| {
                o.kind.framed() && self.should_show(o) && self.monitor_of(o.outer) == here
            })
        });
        used.is_none_or(|f| {
            f.win == c.win || self.ancestors(f.win).contains(&c.win) || self.monitor_of(f.outer) != here
        })
    }

    /// A window that manages itself appeared. Those of the shell bring the taskbar back over a
    /// fullscreen window while they are open.
    pub fn popup_mapped(&mut self, win: Window) {
        if self.clients.contains_key(&win) || self.frames.contains_key(&win) {
            return;
        }
        if self.x.get32(win, self.x.atoms._NFUA_SHELL_POPUP, AtomEnum::CARDINAL, 1) != [1] {
            return;
        }
        let attrs = self.x.conn.get_window_attributes(win).ok().and_then(|c| c.reply().ok());
        let geo = self.x.conn.get_geometry(win).ok().and_then(|c| c.reply().ok());
        if let (Some(MapState::VIEWABLE), Some(g)) = (attrs.map(|a| a.map_state), geo) {
            let r = Rect::new(g.x.into(), g.y.into(), g.width.into(), g.height.into());
            self.shell_popups.insert(win, r);
            self.restack();
        }
    }

    pub fn popup_gone(&mut self, win: Window) {
        if self.shell_popups.remove(&win).is_some() {
            self.restack();
        }
    }

    /// The keyboard went into a dock, or left it.
    pub fn set_focused_dock(&mut self, dock: Option<Window>) {
        if self.focused_dock != dock {
            self.focused_dock = dock;
            self.restack();
        }
    }

    /// Raise `win` together with its parent and sibling dialogs.
    pub fn raise(&mut self, win: Window) {
        let top = self.ancestors(win).last().copied().unwrap_or(win);
        let (mut group, mut rest): (Vec<Window>, Vec<Window>) =
            self.raised.iter().partition(|&&w| w == top || self.ancestors(w).contains(&top));
        group.retain(|&w| w != win);
        rest.extend(group);
        if self.clients.contains_key(&win) {
            rest.push(win);
        }
        self.raised = rest;
        self.restack();
    }

    pub fn lower(&mut self, win: Window) {
        self.raised.retain(|&w| w != win);
        self.raised.insert(0, win);
        self.restack();
    }

    /// Place `win` directly above or below `sibling` in raise order.
    pub fn stack_beside(&mut self, win: Window, sibling: Window, above: bool) {
        if win == sibling || !self.clients.contains_key(&sibling) {
            return;
        }
        self.raised.retain(|&w| w != win);
        let at = self.raised.iter().position(|&w| w == sibling).unwrap_or(0);
        self.raised.insert(at + usize::from(above), win);
        self.restack();
    }

    /// Push the wanted order to the server, touching only frames that really move. Everything goes
    /// below the ceiling window, so menus, OSDs and the lock screen are never covered.
    pub fn restack(&mut self) {
        let items: Vec<stack::Item> = self
            .raised
            .iter()
            .filter_map(|w| self.clients.get(w))
            .map(|c| stack::Item {
                win: c.win,
                layer: c.layer(self.is_borderless_fullscreen(c), self.fullscreen_on_top(c)),
                parent: c.transient_for,
            })
            .collect();
        let new = stack::order(&items);
        if new == self.stacked {
            return;
        }
        for i in stack::changed_span(&self.stacked, &new).rev() {
            // A frame and its resize ring always stay together, the ring below.
            let above = new.get(i + 1).map_or(self.x.check, |w| self.clients[w].grip);
            let c = &self.clients[&new[i]];
            for (w, above) in [(c.frame, above), (c.grip, c.frame)] {
                let aux = ConfigureWindowAux::new().sibling(above).stack_mode(StackMode::BELOW);
                let _ = self.x.conn.configure_window(w, &aux);
            }
        }
        self.x.set_windows(self.x.root, self.x.atoms._NET_CLIENT_LIST_STACKING, &new);
        self.stacked = new;
        if let Some(f) = self.focus {
            self.update_grab(f);
        }
    }

    fn update_client_list(&self) {
        self.x.set_windows(self.x.root, self.x.atoms._NET_CLIENT_LIST, &self.list);
        let live: Vec<Window> = self.stacked.iter().copied().filter(|w| self.clients.contains_key(w)).collect();
        self.x.set_windows(self.x.root, self.x.atoms._NET_CLIENT_LIST_STACKING, &live);
    }

    // -----------------------------------------------------------------------------------------
    // Visibility, desktops, minimize
    // -----------------------------------------------------------------------------------------

    fn should_show(&self, c: &Client) -> bool {
        !c.state.hidden
            && c.on_desktop(self.desktop)
            && !(self.showing_desktop && c.kind.framed())
            && !self.ancestors(c.win).iter().any(|p| self.clients[p].state.hidden)
    }

    /// Map what has to be visible (top first), then unmap the rest, so nothing flashes in between.
    pub fn sync_visibility(&mut self) {
        let order: Vec<Window> = self.raised.iter().rev().copied().collect();
        let (show, hide): (Vec<Window>, Vec<Window>) =
            order.into_iter().partition(|w| self.should_show(&self.clients[w]));
        for w in show {
            let Some(c) = self.clients.get_mut(&w) else { continue };
            if !c.client_mapped {
                c.client_mapped = true;
                let _ = self.x.conn.map_window(w);
            }
            if !c.shown {
                c.shown = true;
                let frame = c.frame;
                self.write_wm_state(w, WM_STATE_NORMAL);
                let _ = self.x.conn.map_window(frame);
                self.update_grip(w);
                self.recheck.insert(w);
            }
        }
        for w in hide {
            self.drop_redirect(w);
            let Some(c) = self.clients.get_mut(&w) else { continue };
            if c.shown {
                c.shown = false;
                let _ = self.x.conn.unmap_window(c.frame);
                self.update_grip(w);
            }
            let Some(c) = self.clients.get_mut(&w) else { continue };
            if c.state.hidden {
                if c.client_mapped {
                    c.client_mapped = false;
                    c.ignore_unmaps += 1;
                    let _ = self.x.conn.unmap_window(w);
                }
                self.write_wm_state(w, WM_STATE_ICONIC);
            } else {
                self.write_wm_state(w, WM_STATE_NORMAL);
            }
        }
        if self.focus.is_some_and(|f| !self.clients.get(&f).is_some_and(|c| c.shown)) {
            self.focus_next(None);
        }
    }

    pub fn minimize(&mut self, win: Window) {
        if self.clients.get(&win).is_some_and(|c| !c.kind.is_shell() && !c.state.hidden) {
            self.close_flyout();
            self.set_state(win, |s| s.hidden = true);
        }
    }

    pub fn showing_desktop(&mut self, on: bool) {
        if self.showing_desktop != on {
            self.close_flyout();
            self.showing_desktop = on;
            self.x.set_cardinals(self.x.root, self.x.atoms._NET_SHOWING_DESKTOP, &[u32::from(on)]);
            self.sync_visibility();
        }
    }

    pub fn switch_desktop(&mut self, d: u32) {
        if d >= self.desktops || d == self.desktop {
            return;
        }
        self.close_flyout();
        self.desktop = d;
        self.x.set_cardinals(self.x.root, self.x.atoms._NET_CURRENT_DESKTOP, &[d]);
        self.showing_desktop(false);
        self.sync_visibility();
        self.update_fullscreen_active();
        // Coming from an empty desktop nothing (or only the wallpaper) holds the focus.
        let idle = self.focus.and_then(|f| self.clients.get(&f)).is_none_or(|c| c.kind.is_shell());
        if idle {
            self.focus_next(None);
        }
    }

    pub fn set_desktop_count(&mut self, n: u32) {
        let n = n.clamp(1, 16);
        if n == self.desktops {
            return;
        }
        self.desktops = n;
        for w in self.list.clone() {
            let Some(c) = self.clients.get_mut(&w) else { continue };
            if c.desktop.is_some_and(|d| d >= n) {
                c.desktop = Some(n - 1);
                self.write_desktop(w);
            }
        }
        self.desktop = self.desktop.min(n - 1);
        self.x.publish_desktops(n, self.desktop);
        self.publish_workarea();
        self.sync_visibility();
        self.update_fullscreen_active();
    }

    /// Move a window and its dialogs to desktop `d` (`None` = all).
    pub fn send_to_desktop(&mut self, win: Window, d: Option<u32>) {
        if d.is_some_and(|d| d >= self.desktops) {
            return;
        }
        for w in self.list.clone() {
            if w != win && !self.ancestors(w).contains(&win) {
                continue;
            }
            if let Some(c) = self.clients.get_mut(&w).filter(|c| !c.kind.is_shell()) {
                c.desktop = d;
                self.write_desktop(w);
            }
        }
        self.sync_visibility();
        self.update_fullscreen_active();
    }

    // -----------------------------------------------------------------------------------------
    // States and properties
    // -----------------------------------------------------------------------------------------

    /// Change `_NET_WM_STATE` through `f` and bring geometry, stacking and visibility in line.
    pub fn set_state(&mut self, win: Window, f: impl FnOnce(&mut State)) {
        self.remember(win);
        let Some(c) = self.clients.get_mut(&win) else { return };
        let old = c.state;
        let mut new = old;
        f(&mut new);
        if !c.can_maximize() {
            // Never start maximizing such a window, but always allow leaving the state.
            new.max_h &= old.max_h;
            new.max_v &= old.max_v;
        }
        if c.kind.is_shell() {
            (new.hidden, new.fullscreen) = (false, false);
        }
        if new.above && new.below {
            (new.above, new.below) = (!old.above, !old.below);
        }
        if new == old {
            return;
        }
        c.state = new;
        if (new.max_h && !old.max_h) || (new.max_v && !old.max_v) {
            c.snap = None;
            c.tile = None;
        }
        if (old.hidden, old.fullscreen, old.max_h, old.max_v) != (new.hidden, new.fullscreen, new.max_h, new.max_v)
            || self.flyout.as_ref().is_some_and(|f| f.target == win)
        {
            self.close_flyout();
        }
        if new.fullscreen {
            // Before anything else: a game must never run through an off-screen pixmap.
            self.drop_redirect(win);
        }
        self.write_state(win);
        let geometry = (old.fullscreen, old.max_h, old.max_v) != (new.fullscreen, new.max_h, new.max_v);
        if geometry {
            self.apply_geometry(win, false);
            self.update_title(win);
        }
        if (old.hidden, old.sticky) != (new.hidden, new.sticky) {
            self.update_struts();
            self.sync_visibility();
        }
        if geometry || (old.above, old.below) != (new.above, new.below) {
            self.restack();
        }
        self.update_fullscreen_active();
        self.recheck.insert(win);
    }

    pub fn toggle_maximize(&mut self, win: Window) {
        self.with_motion(None, |wm| {
            wm.set_state(win, |s| {
                let on = !s.maximized();
                (s.max_h, s.max_v) = (on, on);
            });
        });
    }

    pub fn write_state(&self, win: Window) {
        let Some(c) = self.clients.get(&win) else { return };
        let (conn, a) = (&self.x.conn, &self.x.atoms);
        let _ = conn.change_property32(
            PropMode::REPLACE, win, a._NET_WM_STATE, AtomEnum::ATOM, &c.state.to_atoms(a),
        );
        self.write_restore(win);
    }

    /// Keep what a successor needs to bring the floating geometry and the snap zone back.
    fn write_restore(&self, win: Window) {
        let Some(c) = self.clients.get(&win) else { return };
        let (conn, a) = (&self.x.conn, &self.x.atoms);
        let words = |r: Rect| [r.x as u32, r.y as u32, r.w as u32, r.h as u32];
        if c.is_normal() {
            let _ = conn.delete_property(win, a._NFUA_WM_RESTORE);
        } else if c.is_snapped() {
            self.x.set_cardinals(win, a._NFUA_WM_RESTORE, &[words(c.float), words(c.outer)].concat());
        } else {
            self.x.set_cardinals(win, a._NFUA_WM_RESTORE, &words(c.float));
        }
        match c.snap {
            Some(z) => self.x.set_cardinals(win, a._NFUA_WM_SNAP, &[z.code()]),
            None => {
                let _ = conn.delete_property(win, a._NFUA_WM_SNAP);
            }
        }
    }

    fn write_wm_state(&self, win: Window, state: u32) {
        let a = self.x.atoms.WM_STATE;
        let _ = self.x.conn.change_property32(PropMode::REPLACE, win, a, a, &[state, x11rb::NONE]);
    }

    fn write_desktop(&self, win: Window) {
        if let Some(c) = self.clients.get(&win) {
            self.x.set_cardinals(win, self.x.atoms._NET_WM_DESKTOP, &[c.desktop.unwrap_or(ALL_DESKTOPS)]);
        }
    }

    pub fn write_allowed_actions(&self, win: Window) {
        let Some(c) = self.clients.get(&win) else { return };
        let a = &self.x.atoms;
        let mut v = vec![a._NET_WM_ACTION_CLOSE];
        if !c.kind.is_shell() {
            v.extend([
                a._NET_WM_ACTION_MOVE, a._NET_WM_ACTION_FULLSCREEN, a._NET_WM_ACTION_CHANGE_DESKTOP,
                a._NET_WM_ACTION_ABOVE, a._NET_WM_ACTION_BELOW,
            ]);
        }
        if c.can_resize() {
            v.push(a._NET_WM_ACTION_RESIZE);
        }
        if c.can_minimize() {
            v.push(a._NET_WM_ACTION_MINIMIZE);
        }
        if c.can_maximize() {
            v.extend([a._NET_WM_ACTION_MAXIMIZE_HORZ, a._NET_WM_ACTION_MAXIMIZE_VERT]);
        }
        let _ = self.x.conn.change_property32(
            PropMode::REPLACE, win, a._NET_WM_ALLOWED_ACTIONS, AtomEnum::ATOM, &v,
        );
    }

    /// Ask the client to close, or disconnect it when it does not speak `WM_DELETE_WINDOW`.
    ///
    /// The request goes along with a ping. When that stays unanswered the title says so, and closing
    /// once more opens a detached `End Process / Wait` dialog without blocking the WM loop.
    pub fn close(&mut self, win: Window) {
        let Some(c) = self.clients.get(&win) else { return };
        if c.life == Life::Hung {
            self.open_hung_dialog(win);
            return;
        }
        if !c.protocols.delete {
            let _ = self.x.conn.kill_client(win);
            return;
        }
        let ping = c.protocols.ping && c.life == Life::Fine;
        let time = self.server_time();
        self.send_protocol(win, self.x.atoms.WM_DELETE_WINDOW, time, [0; 3]);
        if ping {
            self.send_protocol(win, self.x.atoms._NET_WM_PING, time, [win, 0, 0]);
            if let Some(c) = self.clients.get_mut(&win) {
                c.life = Life::Asked(Instant::now());
            }
        }
    }

    fn open_hung_dialog(&mut self, win: Window) {
        let Some(title) = self.clients.get(&win).map(|c| c.name.clone()) else { return };
        let pid = self
            .x
            .get32(win, self.x.atoms._NET_WM_PID, AtomEnum::CARDINAL, 1)
            .first()
            .copied()
            .unwrap_or(0);
        self.hung_dialogs.spawn(win, pid, &title);
    }

    pub fn pong(&mut self, win: Window) {
        self.set_life(win, Life::Fine);
    }

    fn set_life(&mut self, win: Window, life: Life) {
        if let Some(c) = self.clients.get_mut(&win) {
            let old = c.life;
            c.life = life;
            if old != life && (old == Life::Hung || life == Life::Hung) {
                c.painted = None;
            }
            self.update_title(win);
            if old == Life::Hung && life != Life::Hung {
                self.hung_dialogs.dismiss(win);
            }
        }
    }

    fn send_protocol(&self, win: Window, what: u32, time: u32, more: [u32; 3]) {
        let data = [what, time, more[0], more[1], more[2]];
        let ev = ClientMessageEvent::new(32, win, self.x.atoms.WM_PROTOCOLS, data);
        let _ = self.x.conn.send_event(false, win, EventMask::NO_EVENT, ev);
    }

    /// Fresh server timestamp; events read on the way are handled later in order.
    fn server_time(&mut self) -> u32 {
        let queue = &mut self.queue;
        self.x.server_time(&mut |e| queue.push_back(e)).unwrap_or(CURRENT_TIME)
    }

    // -----------------------------------------------------------------------------------------
    // Focus
    // -----------------------------------------------------------------------------------------

    /// Give the keyboard to `win` (or park it on the check window) following the ICCCM input models.
    pub fn set_focus(&mut self, win: Option<Window>) {
        let target = win.and_then(|w| self.clients.get(&w)).filter(|c| c.shown && c.focusable());
        let Some(c) = target else {
            let _ = self.x.conn.set_input_focus(InputFocus::POINTER_ROOT, self.x.check, CURRENT_TIME);
            self.mark_active(None);
            return;
        };
        let (win, input, take) = (c.win, c.input, c.protocols.take_focus);
        if input {
            let _ = self.x.conn.set_input_focus(InputFocus::POINTER_ROOT, win, CURRENT_TIME);
        }
        if take {
            // Toolkits hand this timestamp back to SetInputFocus, so it must be a real one.
            let time = self.server_time();
            self.send_protocol(win, self.x.atoms.WM_TAKE_FOCUS, time, [0; 3]);
        }
        self.mark_active(Some(win));
    }

    /// Record which client is active without touching the server focus.
    pub fn mark_active(&mut self, win: Option<Window>) {
        let old = std::mem::replace(&mut self.focus, win);
        if let Some(w) = win {
            self.mru.retain(|&m| m != w);
            self.mru.push(w);
        }
        if old != win {
            for (w, on) in [(old, false), (win, true)] {
                let Some(c) = w.and_then(|w| self.clients.get_mut(&w)) else { continue };
                c.state.focused = on;
                c.state.attention &= !on;
                let w = c.win;
                self.write_state(w);
                self.update_border(w);
                self.update_title(w);
                self.update_grab(w);
            }
            self.restack(); // fullscreen layering depends on the focus
        }
        self.x.set_windows(self.x.root, self.x.atoms._NET_ACTIVE_WINDOW, &[win.unwrap_or(x11rb::NONE)]);
    }

    /// Focus the best remaining window: `prefer`, then the most recently used one, then the desktop.
    pub fn focus_next(&mut self, prefer: Option<Window>) {
        let ok = |w: &Window| {
            self.clients.get(w).is_some_and(|c| c.shown && c.focusable() && c.kind.takes_focus_on_map())
        };
        let pick = prefer
            .filter(|w| ok(w))
            .or_else(|| self.mru.iter().rev().copied().find(|w| ok(w)))
            .or_else(|| self.stacked.iter().rev().copied().find(|w| ok(w)))
            .or_else(|| {
                let desk = |c: &&Client| c.kind == WinType::Desktop && c.shown && c.focusable();
                self.clients.values().find(desk).map(|c| c.win)
            });
        self.set_focus(pick);
    }

    /// Bring a window to the user: right desktop, not minimized, raised, focused.
    pub fn activate(&mut self, win: Window) {
        self.close_flyout();
        let Some(c) = self.clients.get(&win) else { return };
        let desktop = c.desktop.filter(|_| !c.on_desktop(self.desktop));
        self.showing_desktop(false);
        for w in self.ancestors(win).into_iter().chain([win]) {
            self.set_state(w, |s| s.hidden = false);
        }
        if let Some(d) = desktop {
            self.switch_desktop(d);
        }
        self.raise(win);
        self.set_focus(Some(win));
    }

    fn allows_focus_over_fullscreen(&self, win: Window) -> bool {
        let Some(c) = self.clients.get(&win) else { return false };
        if self.focus == Some(win) || c.state.fullscreen || self.is_borderless_fullscreen(c) {
            return true;
        }
        self.ancestors(win).into_iter().any(|a| {
            self.focus == Some(a)
                || self.clients.get(&a).is_some_and(|p| p.state.fullscreen || self.is_borderless_fullscreen(p))
        })
    }

    /// Handle a client `_NET_ACTIVE_WINDOW` request (`source` = EWMH `d[0]`).
    /// Prevents focus stealing or virtual-desktop switches during drags or by background apps over
    /// fullscreen games, setting `_NET_WM_STATE_DEMANDS_ATTENTION` instead.
    pub fn activate_request(&mut self, win: Window, source: u32) {
        if !self.clients.contains_key(&win) {
            return;
        }
        if should_block_activate(
            source,
            self.drag.is_some(),
            self.fullscreen_active(),
            self.allows_focus_over_fullscreen(win),
        ) {
            if self.focus != Some(win) {
                self.set_state(win, |s| s.attention = true);
            }
            return;
        }
        self.activate(win);
    }

    /// Install the click-to-focus grab on every window a click should focus or raise.
    pub fn update_grab(&mut self, win: Window) {
        let Some(c) = self.clients.get(&win) else { return };
        let on_top = || {
            // Own dialogs above do not count, they are raised together with the window.
            self.stacked
                .iter()
                .rev()
                .filter_map(|w| self.clients.get(w))
                .filter(|o| o.shown && o.kind.framed() && !self.ancestors(o.win).contains(&win))
                .find(|o| {
                    o.layer(self.is_borderless_fullscreen(o), true)
                        <= c.layer(self.is_borderless_fullscreen(c), true)
                })
                .is_none_or(|o| o.win == win)
        };
        let want = c.kind.takes_focus_on_click() && !(self.focus == Some(win) && on_top());
        if want == c.grabbed {
            return;
        }
        let conn = &self.x.conn;
        for b in FOCUS_BUTTONS {
            let _ = if want {
                conn.grab_button(
                    false, win, EventMask::BUTTON_PRESS, GrabMode::SYNC, GrabMode::ASYNC,
                    x11rb::NONE, x11rb::NONE, b, ModMask::ANY,
                )
            } else {
                conn.ungrab_button(b, win, ModMask::ANY)
            };
        }
        if let Some(c) = self.clients.get_mut(&win) {
            c.grabbed = want;
        }
    }

    /// Click anywhere on a window.
    pub fn clicked(&mut self, win: Window) {
        let Some(c) = self.clients.get(&win) else { return };
        if !c.kind.takes_focus_on_click() {
            return;
        }
        self.raise(win);
        if self.focus != Some(win) {
            self.set_focus(Some(win));
        }
    }

    pub fn pointer_entered(&mut self, win: Window) {
        let wanted = self.conf.focus_mode == FocusMode::Sloppy
            && self.drag.is_none()
            && self.focus != Some(win)
            && self.clients.get(&win).is_some_and(|c| c.kind.takes_focus_on_map());
        if wanted {
            self.set_focus(Some(win));
        }
    }

    // -----------------------------------------------------------------------------------------
    // Interactive move / resize
    // -----------------------------------------------------------------------------------------

    /// Physical pixel gap between tiled windows from `conf.snap_gap_px`.
    pub fn snap_gap_px(&self) -> i32 {
        if self.conf.snap_gap_px <= 0 {
            0
        } else {
            self.renderer.metrics.px(self.conf.snap_gap_px)
        }
    }

    /// Grab the pointer and start dragging. `button` (1-based) must still be held when given.
    pub fn begin_drag(&mut self, win: Window, op: DragOp, at: (i32, i32), button: Option<u8>, mods: u16) {
        self.close_flyout();
        self.max_hover_due = None;
        let Some(c) = self.clients.get(&win) else { return };
        let allowed = match op {
            DragOp::Move => may_move(c),
            DragOp::Resize(_) => !c.state.fullscreen && !c.state.maximized() && c.can_resize(),
        };
        if !allowed || self.drag.is_some() {
            return;
        }
        let cursor = match op {
            DragOp::Move => x11rb::NONE,
            DragOp::Resize(e) => self.cursors.cursor_id(&self.x.conn, frame::edge_cursor(e)),
        };
        let conn = &self.x.conn;
        let mask = EventMask::BUTTON_PRESS | EventMask::BUTTON_RELEASE | EventMask::POINTER_MOTION;
        let grab = conn
            .grab_pointer(
                false, self.x.root, mask, GrabMode::ASYNC, GrabMode::ASYNC, x11rb::NONE, cursor, CURRENT_TIME,
            )
            .ok();
        // Asked together with the grab: one round trip before the drag starts, not two.
        let button = button.filter(|b| (1..=5).contains(b));
        let pointer = button.and_then(|_| conn.query_pointer(self.x.root).ok());
        let status = grab.and_then(|c| c.reply().ok()).map(|r| r.status);
        if status != Some(GrabStatus::SUCCESS) {
            return;
        }
        // The button can be up again by the time a client's request arrives: never stick to the pointer.
        let reply = pointer.and_then(|c| c.reply().ok());
        if let Some(b) = button {
            let held = reply.is_some_and(|p| u16::from(p.mask) & (0x80 << b) != 0);
            if !held {
                let _ = conn.ungrab_pointer(CURRENT_TIME);
                return;
            }
        }
        // Grabbed mid-flight: it stops right where it is, so the pointer takes it from there.
        let resume = self.stop_motion_for_drag(win);
        let Some((origin, origin_outer, snapped, desktop)) =
            self.clients.get(&win).map(|c| (c.float, c.outer, c.is_snapped(), c.desktop))
        else {
            let _ = self.x.conn.ungrab_pointer(CURRENT_TIME);
            return;
        };

        // Detect adjacent snapped neighbors along the dragged border for glued seam resize.
        // Holding Alt (Mod1 = 1 << 3) temporarily detaches to resize only this window.
        self.glued.clear();
        let mut glued_float = None;
        if let DragOp::Resize(edges) = op {
            const ALT_MASK: u16 = 1 << 3;
            if self.conf.snap_resize_adjacent && snapped && (mods & ALT_MASK) == 0 {
                let here_mon = self.monitor_of(origin_outer);
                let m = &self.renderer.metrics;
                let cands: Vec<SeamCandidate> = self
                    .clients
                    .values()
                    .filter(|o| {
                        o.win != win
                            && o.shown
                            && !o.state.hidden
                            && !o.state.fullscreen
                            && !o.state.maximized()
                            && o.can_resize()
                            && o.is_snapped()
                            && o.on_desktop(desktop.unwrap_or(self.desktop))
                            && self.monitor_of(o.outer) == here_mon
                    })
                    .map(|o| {
                        let (mcw, mch) = m.min_client(o.decorated());
                        let min_cw = o.hints.min.0.max(mcw);
                        let min_ch = o.hints.min.1.max(mch);
                        SeamCandidate {
                            win: o.win,
                            outer: o.outer,
                            min_outer: o.extents.outer_size(min_cw, min_ch),
                            snapped: true,
                        }
                    })
                    .collect();
                self.glued = organize::find_glued_partners(
                    win,
                    origin_outer,
                    snapped,
                    edges,
                    &cands,
                    self.snap_gap_px(),
                );
                if !self.glued.is_empty() {
                    glued_float = Some(origin);
                }
            }
        }

        self.pointer_track.clear();
        let mut drag = Drag::new(win, op, at, origin);
        drag.resume = resume;
        drag.origin_outer = origin_outer;
        drag.glued_float = glued_float;
        drag.drag_button = button;
        drag.resize_pace = self.sync.refresh();
        self.drag = Some(drag);
    }

    /// Record an X11 `MotionNotify` pointer sample before motion coalescing for throw velocity.
    pub(crate) fn record_drag_motion(&mut self, x: i32, y: i32, time_ms: u32) {
        if self.physics.enabled() && self.drag.is_some_and(|d| d.op == DragOp::Move) {
            self.pointer_track.push_x11(x, y, time_ms, Instant::now());
        }
    }

    /// Record the X11 `ButtonRelease` server timestamp so release stillness matches the motion stream.
    pub(crate) fn note_drag_release(&mut self, time_ms: u32) {
        if self.physics.enabled() && self.drag.is_some_and(|d| d.op == DragOp::Move) {
            self.pointer_track.note_release_x11(time_ms, Instant::now());
        }
    }

    pub fn drag_motion(&mut self, x: i32, y: i32, mods: u16) {
        const SHIFT_MASK: u16 = 1;
        const CTRL_MASK: u16 = 1 << 2;
        let Some(mut d) = self.drag else { return };
        let Some(c) = self.clients.get(&d.win) else { return };
        if d.op == DragOp::Move && self.physics.enabled() && !self.pointer_track.used_x11() {
            self.pointer_track.push(x, y, Instant::now());
        }
        let threshold = (4.0 * self.renderer.metrics.scale) as i32;
        if !d.began {
            let hit_stretch_edge = match d.op {
                DragOp::Resize(e) if self.glued.is_empty() && (y - d.start.1).abs() >= 1 => {
                    self.resize_stretch_target(c, e, y).is_some()
                }
                _ => false,
            };
            if !hit_stretch_edge && (x - d.start.0).abs() < threshold && (y - d.start.1).abs() < threshold {
                return;
            }
            d.began = true;
            if self.glued.is_empty() && (c.state.max_h || c.state.max_v || c.is_snapped()) {
                let snapped = c.is_snapped();
                let (float, outer, inner) = (c.float, c.outer, c.inner());
                d.origin = match d.op {
                    DragOp::Move if snapped => {
                        let (w, _) = c.extents.outer_size(float.w, float.h);
                        let (x, y) = snap::unsnap_origin(d.start.0, outer.y, w);
                        Rect { x, y, ..float }
                    }
                    // Restore under the pointer, keeping its relative place on the title bar.
                    DragOp::Move => {
                        let grab = i64::from(d.start.0 - outer.x) * i64::from(float.w) / i64::from(outer.w.max(1));
                        Rect { x: d.start.0 - grab as i32, y: outer.y, ..float }
                    }
                    DragOp::Resize(_) => Rect::new(outer.x, outer.y, inner.w, inner.h),
                };
                let origin = d.origin;
                if let Some(c) = self.clients.get_mut(&d.win) {
                    c.float = origin;
                    c.snap = None;
                    c.tile = None;
                }
                self.set_state(d.win, |s| (s.max_h, s.max_v) = (false, false));
                self.write_restore(d.win);
            }
            self.drag = Some(d);
        }

        // Glued seam resize: update primary + every adjacent partner in lockstep!
        if let DragOp::Resize(edges) = d.op {
            if !self.glued.is_empty() {
                let (dx, dy) = (x - d.start.0, y - d.start.1);
                let wa = self.workarea_of(d.origin_outer);
                let gap = self.snap_gap_px();
                let m = &self.renderer.metrics;
                let c = &self.clients[&d.win];
                let (mcw, mch) = m.min_client(c.decorated());
                let p_min = c.extents.outer_size(c.hints.min.0.max(mcw), c.hints.min.1.max(mch));
                let (p_next, partners_next) = organize::solve_glued_resize(
                    d.origin_outer, p_min, edges, dx, dy, &self.glued, wa,
                );
                let now = Instant::now();
                let apply = d.may_apply(now);
                let p_tile = TileRect::from_outer(p_next, wa, gap);
                if let (Some(c), Some(t)) = (self.clients.get_mut(&d.win), p_tile) {
                    c.snap = t.to_zone();
                    c.tile = Some(TilePlacement::custom(t, None));
                }
                for &(pw, pr) in &partners_next {
                    if let (Some(pc), Some(pt)) = (self.clients.get_mut(&pw), TileRect::from_outer(pr, wa, gap)) {
                        pc.snap = pt.to_zone();
                        pc.tile = Some(TilePlacement::custom(pt, None));
                    }
                }
                if apply {
                    d.sync_wait = None;
                    self.drag = Some(d);
                    self.apply_geometry(d.win, false);
                    for &(pw, _) in &partners_next {
                        self.apply_geometry(pw, false);
                    }
                    d.sync_wait = self.drag.and_then(|cur| cur.sync_wait);
                }
                d.note_geometry(now, apply);
                self.drag = Some(d);
                return;
            }
        }

        let c = &self.clients[&d.win];
        let (dx, dy) = (x - d.start.0, y - d.start.1);
        let m = &self.renderer.metrics;
        let next = match d.op {
            DragOp::Move => {
                let wa = self.workarea_of(Rect::new(x, y, 1, 1));
                let mut r = Rect { x: d.origin.x + dx, y: d.origin.y + dy, ..d.origin };
                if c.decorated() {
                    // The title bar stays reachable: never above the workarea or below its end.
                    r.y = r.y.clamp(wa.y, (wa.bottom() - m.title / 2).max(wa.y));
                }
                if c.is_normal() {
                    let (w, h) = m.extents(c.decorated(), false).outer_size(r.w, r.h);
                    // A reused buffer: nothing is allocated per motion.
                    let mut areas = std::mem::take(&mut self.drag_areas);
                    areas.clear();
                    areas.extend(self.monitors.iter().map(|&a| self.workarea_in(a)));
                    r.x = d.magnet.pull(Rect { w, h, ..r }, &areas, m.px(self.conf.edge_magnet_px));
                    self.drag_areas = areas;
                }
                r
            }
            DragOp::Resize(e) => e.apply(d.origin, dx, dy, &c.hints, m.min_client(c.decorated())),
        };
        let can_snap = self.conf.edge_snap && c.can_snap();
        let shift_zones_active =
            d.op == DragOp::Move && can_snap && self.conf.shift_zones && (mods & SHIFT_MASK) != 0;

        let target = if shift_zones_active {
            self.top_bar.hide(&self.x.conn);
            let wa = self.workarea_of(Rect::new(x, y, 1, 1));
            let preset = self.conf.zone_preset;
            let gap = self.snap_gap_px();
            let span_multi = (mods & CTRL_MASK) != 0;
            self.power_zones
                .update(
                    &self.x.conn,
                    self.x.root,
                    &mut self.renderer,
                    PowerZonesInput { wa, preset, gap_px: gap, x, y, span_multi },
                )
                .map(|(tile, slot)| Target::Tile(TilePlacement { tile, layout: Some(preset), slot }))
        } else {
            if self.power_zones.is_open() {
                self.power_zones.hide(&self.x.conn);
            }
            match d.op {
                DragOp::Move if can_snap && self.conf.snap_bar => {
                    let mon = self.monitors.iter().copied().find(|m| m.contains(x, y));
                    let scale = self.renderer.metrics.scale;
                    if let Some(monitor) = mon.filter(|&m| organize::top_bar_trigger(x, y, m, scale, self.top_bar.is_open())) {
                        let hovered = self.top_bar.update(&self.x.conn, self.x.root, &mut self.renderer, monitor, x, y);
                        hovered.and_then(|(layout, slot)| TilePlacement::from_layout(layout, slot).map(Target::Tile))
                    } else {
                        self.top_bar.hide(&self.x.conn);
                        let c = &self.clients[&d.win];
                        self.snap_target(c, x, y)
                    }
                }
                DragOp::Move => {
                    let c = &self.clients[&d.win];
                    self.snap_target(c, x, y)
                }
                DragOp::Resize(e) => {
                    let c = &self.clients[&d.win];
                    self.resize_stretch_target(c, e, y)
                }
            }
        };

        let c_float = self.clients[&d.win].float;
        // The same geometry again (pointer jitter inside a clamp or the magnet): nothing to send, and
        // the pace is left for the next real change.
        if next != c_float || d.pending {
            if let Some(c) = self.clients.get_mut(&d.win) {
                c.float = next;
            }
            // The first geometry goes out at once, then one per pace; a held-back one goes out from the
            // main loop when its pace is over, or on release.
            let now = Instant::now();
            let apply = d.may_apply(now);
            if apply {
                d.sync_wait = None;
                self.drag = Some(d);
                self.apply_geometry(d.win, false);
                d.sync_wait = self.drag.and_then(|cur| cur.sync_wait);
            }
            d.note_geometry(now, apply);
        }
        let old_target = d.target;
        d.target = target;
        self.drag = Some(d);
        if shift_zones_active {
            // PowerZonesOverlay draws its own live frame highlight.
            self.preview.hide(&self.x.conn);
        } else if target != old_target {
            self.show_preview(d.win, target, x, y);
        }
    }

    /// Re-evaluate Shift/Ctrl drag modifiers immediately on raw key press/release while moving.
    pub fn refresh_drag_modifiers(&mut self) {
        if !self.drag.is_some_and(|d| d.op == DragOp::Move && self.conf.shift_zones && self.conf.edge_snap) {
            return;
        }
        if let Some(p) = self.x.conn.query_pointer(self.x.root).ok().and_then(|c| c.reply().ok()) {
            self.drag_motion(p.root_x.into(), p.root_y.into(), u16::from(p.mask));
        }
    }

    fn snap_target(&self, c: &Client, x: i32, y: i32) -> Option<Target> {
        if !self.conf.edge_snap || !c.can_snap() {
            return None;
        }
        let monitor = *self.monitors.iter().find(|m| m.contains(x, y))?;
        snap::zone_at(x, y, monitor, self.renderer.metrics.scale)
            .filter(|t| *t != Target::Maximize || c.can_maximize())
    }

    /// Top-edge or bottom-edge resize pushed all the way to the top or bottom of the workarea
    /// triggers vertical full-height stretch (keeping the window's horizontal position and width).
    fn resize_stretch_target(&self, c: &Client, e: ResizeEdges, y: i32) -> Option<Target> {
        if !self.conf.edge_snap || !self.conf.vertical_stretch || !c.can_maximize() || !c.is_normal() {
            return None;
        }
        snap::stretch_at(e, y, self.workarea_of(c.outer), self.renderer.metrics.scale)
    }

    fn show_preview(&mut self, win: Window, target: Option<Target>, x: i32, y: i32) {
        let (Some(target), Some(c)) = (target, self.clients.get(&win)) else {
            return self.preview.hide(&self.x.conn);
        };
        let wa = self.workarea_of(Rect::new(x, y, 1, 1));
        let gap = self.snap_gap_px();
        let r = match target {
            Target::Maximize => wa,
            Target::Zone(z) => {
                if gap > 0 {
                    TileRect::from_zone(z).fit(wa, gap, &c.hints, c.extents)
                } else {
                    z.fit(wa, &c.hints, c.extents)
                }
            }
            Target::Tile(tp) => tp.tile.fit(wa, gap, &c.hints, c.extents),
            Target::VerticalStretch => {
                let wa = self.workarea_of(c.outer);
                Rect::new(c.outer.x, wa.y, c.outer.w, wa.h)
            }
        };
        // The theme file is read once per drag, not on every zone the pointer crosses.
        let cached = self.drag.and_then(|d| d.accent);
        let accent = cached.unwrap_or_else(|| {
            let rgb = theme::hex_to_rgb(&theme::current_theme().accent);
            frame::pixel(rgb.unwrap_or(self.renderer.palette.border_active))
        });
        if let Some(d) = self.drag.as_mut() {
            d.accent = Some(accent);
        }
        self.preview.show(&self.x.conn, self.x.root, r, self.renderer.metrics.scale, accent);
    }

    /// Exact duration the main loop may sleep before a held-back move or resize is due.
    pub fn next_drag_wait(&self) -> Option<Duration> {
        self.drag.and_then(|d| d.wait(Instant::now()))
    }

    /// How long the main loop may sleep (rounded up to ms) before a held-back move or resize is due.
    pub fn next_drag_wait_ms(&self) -> Option<i32> {
        self.drag.and_then(|d| d.wait_ms(Instant::now()))
    }

    /// Whether a held-back drag geometry is currently ready to flush.
    pub fn drag_flush_due_now(&self) -> bool {
        let now = Instant::now();
        self.drag.is_some_and(|d| d.pending && d.may_apply(now))
    }

    /// Send the held-back move or resize once its pace is over, so the window lands exactly under
    /// the pointer the moment the mouse stops.
    pub fn flush_pending_drag(&mut self) {
        let Some(mut d) = self.drag else { return };
        let now = Instant::now();
        if d.pending && d.may_apply(now) {
            d.sync_wait = None;
            self.drag = Some(d);
            self.apply_geometry(d.win, false);
            for p in self.glued.clone() {
                self.apply_geometry(p.win, false);
            }
            // The poll timeout fired with no event behind it: nothing else flushes this request.
            let _ = self.x.conn.flush();
            d.sync_wait = self.drag.and_then(|cur| cur.sync_wait);
            d.note_geometry(now, true);
            self.drag = Some(d);
        }
    }

    /// Send a held-back move or resize now, whatever the pace says, and flush: what the control
    /// socket reports (`--status`) is then what the server shows.
    pub fn commit_pending_drag(&mut self) {
        let Some(mut d) = self.drag.filter(|d| d.pending) else { return };
        let now = Instant::now();
        d.sync_wait = None;
        self.drag = Some(d);
        self.apply_geometry(d.win, false);
        for p in self.glued.clone() {
            self.apply_geometry(p.win, false);
        }
        d.sync_wait = self.drag.and_then(|cur| cur.sync_wait);
        d.note_geometry(now, true);
        self.drag = Some(d);
        let _ = self.x.conn.flush();
    }

    /// Stop dragging; the window stays where it is (with the held-back move or resize sent first,
    /// whatever the pace says, so the window lands exactly at the pointer).
    pub fn end_drag(&mut self) {
        if let Some(d) = self.drag.filter(|d| d.pending) {
            self.apply_geometry(d.win, false);
            for p in self.glued.clone() {
                self.apply_geometry(p.win, false);
            }
        }
        if let Some(d) = self.drag.take() {
            self.preview.hide(&self.x.conn);
            self.top_bar.hide(&self.x.conn);
            self.power_zones.hide(&self.x.conn);
            let glued = std::mem::take(&mut self.glued);
            let _ = self.x.conn.ungrab_pointer(CURRENT_TIME);
            // Skipped on every move tick: whether the window now covers a monitor, once.
            if self.clients.get(&d.win).is_some_and(|c| c.listed || !c.counters.is_empty()) {
                self.recheck.insert(d.win);
            }
            for p in glued {
                if self.clients.get(&p.win).is_some_and(|c| c.listed || !c.counters.is_empty()) {
                    self.recheck.insert(p.win);
                }
            }
        }
    }

    /// The button was released: stop dragging and fill the snap zone under the pointer, if any.
    pub fn finish_drag(&mut self, x: i32, y: i32) {
        let drag = self.drag;
        let was_glued = !self.glued.is_empty();
        // Measured before anything else moves: how fast the pointer went as the button came up.
        let velocity = drag
            .filter(|d| d.op == DragOp::Move && self.physics.enabled())
            .map_or((0.0, 0.0), |_| self.pointer_track.release_velocity(Instant::now()));
        self.pointer_track.clear();
        self.end_drag();
        let Some(d) = drag else { return };
        if !d.began {
            // A plain click on a window that was gliding: it glides on.
            if let Some(float) = d.resume {
                if let Some(c) = self.clients.get_mut(&d.win) {
                    c.float = float;
                }
                self.with_motion(None, |wm| wm.apply_geometry(d.win, false));
            }
            return;
        }
        if was_glued {
            // Keep pre-snap floating restore geometry intact after glued seam resize.
            if let Some(orig_float) = d.glued_float {
                if let Some(c) = self.clients.get_mut(&d.win) {
                    c.float = orig_float;
                }
                self.write_restore(d.win);
            }
            return;
        }
        let Some(target) = d.target else {
            if d.op == DragOp::Move {
                self.glide(d.win, velocity);
            }
            return self.remember(d.win);
        };
        let monitor = self.monitor_of(Rect::new(x, y, 1, 1));
        // Un-snapping later gives back the geometry from before this drag.
        if let Some(c) = self.clients.get_mut(&d.win) {
            c.float = d.origin;
        }
        // The zone fills with the speed of the throw that brought the window there.
        let throw = physics::is_throw(velocity).then_some(velocity);
        self.with_motion(throw, |wm| match target {
            Target::Zone(z) => wm.snap_to(d.win, z, monitor),
            Target::Tile(tp) => wm.snap_tile(d.win, tp, monitor, true),
            Target::Maximize => {
                wm.move_float(d.win, monitor);
                wm.set_state(d.win, |s| (s.max_h, s.max_v) = (true, true));
            }
            Target::VerticalStretch => {
                wm.set_state(d.win, |s| s.max_v = true);
            }
        });
    }

    /// A window flicked free carries on with momentum ([`physics::flick`]): `elastic` a little way
    /// with friction and a soft bounce off the workarea edges, `springs` half as far, eased in with no
    /// bounce. It always comes to rest fully inside the workarea (when it fits); `off` stays put.
    fn glide(&mut self, win: Window, velocity: (f64, f64)) {
        let Some(c) = self.clients.get(&win).filter(|c| self.may_glide(c)) else { return };
        if c.is_snapped() || c.state.maximized() {
            return;
        }
        let area = self.workarea_of(c.outer);
        let Some((to, start)) = physics::flick(self.physics.mode(), c.outer, velocity, area) else { return };
        if let Some(c) = self.clients.get_mut(&win) {
            (c.float.x, c.float.y) = (to.x, to.y);
        }
        self.with_motion(Some(start), |wm| wm.apply_geometry(win, false));
    }

    // -----------------------------------------------------------------------------------------
    // Snapping, organizing layouts, Snap Assist and window keys
    // -----------------------------------------------------------------------------------------

    /// Move the floating geometry to `monitor`, keeping its place relative to the monitor corner.
    fn move_float(&mut self, win: Window, monitor: usize) {
        let Some(c) = self.clients.get(&win) else { return };
        let e = self.renderer.metrics.extents(c.decorated(), false);
        let (w, h) = e.outer_size(c.float.w, c.float.h);
        let outer = Rect::new(c.float.x, c.float.y, w, h);
        let from = self.monitor_of(outer);
        if from == monitor {
            return;
        }
        let (a, b) = (self.monitors[from], self.monitors[monitor]);
        let area = geom::workarea(b, &self.struts, self.screen.w, self.screen.h);
        let o = clamp_into(Rect { x: outer.x - a.x + b.x, y: outer.y - a.y + b.y, ..outer }, area);
        if let Some(c) = self.clients.get_mut(&win) {
            (c.float.x, c.float.y) = (o.x, o.y);
        }
    }

    /// Fill `zone` of `monitor`, remembering the floating geometry and notifying Snap Assist.
    pub fn snap_to(&mut self, win: Window, zone: Zone, monitor: usize) {
        self.snap_tile(win, TilePlacement::from_zone(zone), monitor, true);
    }

    /// Fill an arbitrary layout `placement` on `monitor`, remembering the floating geometry.
    pub fn snap_tile(&mut self, win: Window, placement: TilePlacement, monitor: usize, offer_assist: bool) {
        self.with_motion(None, |wm| wm.snap_tile_now(win, placement, monitor, offer_assist));
    }

    fn snap_tile_now(&mut self, win: Window, placement: TilePlacement, monitor: usize, offer_assist: bool) {
        if !self.clients.get(&win).is_some_and(Client::can_snap) {
            return;
        }
        self.remember(win);
        self.move_float(win, monitor);
        if let Some(c) = self.clients.get_mut(&win) {
            c.snap = placement.tile.to_zone();
            c.tile = Some(placement);
        }
        self.set_state(win, |s| (s.max_h, s.max_v) = (false, false));
        self.apply_geometry(win, false);
        self.write_restore(win);
        if offer_assist {
            self.fire_snap_assist(win, placement, monitor);
        }
    }

    /// Handle `_NFUA_WM_SNAP_RECT` from Snap Assist (`nfua-alttab`): snap `win` natively into the
    /// offered fractional tile so it preserves `float`, joins glued seams, and glides if enabled.
    pub fn on_snap_rect_message(&mut self, win: Window, d: &[u32; 5]) {
        let Some(c) = self.clients.get(&win).filter(|c| c.can_snap()) else { return };
        let tile = TileRect::new(d[0] as u16, d[1] as u16, d[2] as u16, d[3] as u16);
        if !tile.is_valid() {
            return;
        }
        let packed = d[4];
        let layout = LayoutId::from_code((packed >> 8) & 0xff);
        let slot_raw = (packed & 0xff) as usize;
        let slot = (slot_raw < 255).then_some(slot_raw);
        let chain = (packed & (1 << 16)) != 0;
        let mon_idx = ((packed >> 17) & 0x1f) as usize;
        let monitor = if mon_idx < self.monitors.len() && (packed & (1 << 22)) != 0 {
            mon_idx
        } else {
            self.monitor_of(c.outer)
        };
        if c.state.hidden {
            self.set_state(win, |s| s.hidden = false);
        }
        self.activate(win);
        let placement = TilePlacement { tile, layout, slot };
        self.snap_tile(win, placement, monitor, chain);
    }

    /// Ask `nfua-alttab` to open Snap Assist inside the next unoccupied sibling slot on `monitor`.
    fn fire_snap_assist(&self, win: Window, placed: TilePlacement, monitor: usize) {
        if !self.conf.snap_assist {
            return;
        }
        let Some(mon_rect) = self.monitors.get(monitor).copied() else { return };
        let wa = self.workarea_in(mon_rect);
        let gap = self.snap_gap_px();
        let desktop = self.clients.get(&win).and_then(|c| c.desktop).unwrap_or(self.desktop);
        let mut occupied = Vec::new();
        let mut has_other_candidate = false;
        for o in self.clients.values() {
            if o.win == win || !o.kind.framed() || o.state.skip_taskbar {
                continue;
            }
            if o.shown && !o.state.hidden && o.on_desktop(desktop) {
                has_other_candidate = true;
                if self.monitor_of(o.outer) == monitor {
                    occupied.push(o.outer);
                }
            }
        }
        if !has_other_candidate {
            return;
        }
        if let Some((next_tile, next_rect, next_layout, next_slot)) =
            organize::next_free_slot(placed, wa, gap, &occupied)
        {
            let _ = organize::notify_snap_assist(win, next_rect, next_tile, next_layout, next_slot);
        }
    }

    /// Back to the floating geometry from maximized or snapped.
    pub fn restore(&mut self, win: Window) {
        self.with_motion(None, |wm| wm.restore_now(win));
    }

    fn restore_now(&mut self, win: Window) {
        if let Some(c) = self.clients.get_mut(&win).filter(|c| !c.state.fullscreen) {
            c.snap = None;
            c.tile = None;
            self.set_state(win, |s| (s.max_h, s.max_v) = (false, false));
            self.apply_geometry(win, false);
            self.write_restore(win);
        }
    }

    /// Open the Snap Layouts Flyout for `win`. When `keyboard_mode` is true (`Super+Z`), grab the
    /// keyboard so arrows / Tab / 1..6 / Enter / Esc work without touching the mouse.
    pub fn open_flyout(&mut self, win: Window, keyboard_mode: bool) {
        self.close_flyout();
        self.max_hover_due = None;
        self.flyout_leave_due = None;
        let Some(c) = self.clients.get(&win).filter(|c| c.can_snap() && c.shown && !c.state.hidden) else {
            return;
        };
        let wa = self.workarea_of(c.outer);
        let anchor = if c.decorated() && c.extents.top > 0 {
            let m = &self.renderer.metrics;
            let bx = match m.side {
                frame::ButtonSide::Right => c.outer.right() - m.button_w * 2 + m.button_w / 2,
                frame::ButtonSide::Left => c.outer.x + m.button_w * 2,
            };
            (bx, c.outer.y + c.extents.top)
        } else {
            // Frameless CSD window (e.g. web browser / IDE): anchor near its top-right corner.
            (c.outer.right() - self.renderer.metrics.px(48), c.outer.y + self.renderer.metrics.px(36))
        };
        let Some(fly) = LayoutFlyout::open(
            &self.x.conn,
            self.x.root,
            &mut self.renderer,
            win,
            anchor,
            wa,
            keyboard_mode,
        ) else {
            return;
        };
        if keyboard_mode {
            let _ = self.x.conn.grab_keyboard(
                false,
                self.x.root,
                CURRENT_TIME,
                GrabMode::ASYNC,
                GrabMode::ASYNC,
            );
            // Also grab pointer (`owner_events = true`) so clicking any window outside the flyout
            // cleanly dismisses it and releases the keyboard grab.
            let mask = EventMask::BUTTON_PRESS | EventMask::BUTTON_RELEASE | EventMask::POINTER_MOTION;
            let _ = self.x.conn.grab_pointer(
                true,
                self.x.root,
                mask,
                GrabMode::ASYNC,
                GrabMode::ASYNC,
                x11rb::NONE,
                x11rb::NONE,
                CURRENT_TIME,
            );
        }
        let initial_hover = fly.hovered;
        self.flyout = Some(fly);
        if let Some((layout, slot)) = initial_hover {
            self.preview_flyout_slot(win, layout, slot);
        }
    }

    pub fn close_flyout(&mut self) {
        self.flyout_leave_due = None;
        if let Some(fly) = self.flyout.take() {
            if fly.keyboard_mode {
                let _ = self.x.conn.ungrab_keyboard(CURRENT_TIME);
                if self.drag.is_none() {
                    let _ = self.x.conn.ungrab_pointer(CURRENT_TIME);
                }
            }
            fly.destroy(&self.x.conn);
            if self.drag.is_none() {
                self.preview.hide(&self.x.conn);
            }
        }
    }

    fn preview_flyout_slot(&mut self, target_win: Window, layout: LayoutId, slot: usize) {
        let Some(tp) = TilePlacement::from_layout(layout, slot) else { return };
        let Some(c) = self.clients.get(&target_win) else { return };
        let wa = self.workarea_of(c.outer);
        let r = tp.tile.fit(wa, self.snap_gap_px(), &c.hints, c.extents);
        let rgb = theme::hex_to_rgb(&theme::current_theme().accent);
        let accent = frame::pixel(rgb.unwrap_or(self.renderer.palette.border_active));
        self.preview.show(&self.x.conn, self.x.root, r, self.renderer.metrics.scale, accent);
        // Keep the Flyout stacked cleanly above the full-screen Preview outline.
        if let Some(fly) = self.flyout.as_ref() {
            let _ = self
                .x
                .conn
                .configure_window(fly.win, &ConfigureWindowAux::new().stack_mode(StackMode::ABOVE));
        }
    }

    pub fn flyout_motion(&mut self, root_x: i32, root_y: i32) {
        self.flyout_leave_due = None;
        let (target_win, changed, hovered) = {
            let Some(fly) = self.flyout.as_mut() else { return };
            let ch = fly.set_hover(&self.x.conn, &mut self.renderer, root_x, root_y);
            (fly.target, ch, fly.hovered)
        };
        if changed {
            match hovered {
                Some((layout, slot)) => self.preview_flyout_slot(target_win, layout, slot),
                None => self.preview.hide(&self.x.conn),
            }
        }
    }

    pub fn flyout_click(&mut self, root_x: i32, root_y: i32) {
        let picked = self.flyout.as_ref().and_then(|f| f.geom.hit(root_x, root_y).map(|p| (f.target, p)));
        self.close_flyout();
        if let Some((target_win, (layout, slot))) = picked {
            self.apply_flyout_pick(target_win, layout, slot);
        }
    }

    pub fn flyout_leave(&mut self) {
        if self.flyout.as_ref().is_some_and(|f| !f.keyboard_mode) {
            self.flyout_leave_due = Some(Instant::now() + FLYOUT_LEAVE_GRACE);
        }
    }

    pub fn flyout_enter(&mut self) {
        self.flyout_leave_due = None;
    }

    /// Handle a KeyPress while the `Super+Z` Snap Layouts Flyout is open. Returns true if consumed.
    pub fn flyout_key(&mut self, keycode: u8) -> bool {
        if self.flyout.is_none() {
            return false;
        }
        let map = nfua_common_rs::shm_surface::PhysicalKeys::from_connection(&self.x.conn);
        let is = |sym: u32| map.code_for_keysym(sym) == Some(keycode);
        const XK_ESCAPE: u32 = 0xff1b;
        const XK_RETURN: u32 = 0xff0d;
        const XK_KP_ENTER: u32 = 0xff8d;
        const XK_TAB: u32 = 0xff09;
        const XK_LEFT: u32 = 0xff51;
        const XK_UP: u32 = 0xff52;
        const XK_RIGHT: u32 = 0xff53;
        const XK_DOWN: u32 = 0xff54;

        if is(XK_ESCAPE) {
            self.close_flyout();
            return true;
        }
        if is(XK_RETURN) || is(XK_KP_ENTER) {
            let picked = self.flyout.as_ref().and_then(|f| f.hovered.map(|p| (f.target, p)));
            self.close_flyout();
            if let Some((target_win, (layout, slot))) = picked {
                self.apply_flyout_pick(target_win, layout, slot);
            }
            return true;
        }
        let delta = if is(XK_RIGHT) || is(XK_TAB) {
            Some(1)
        } else if is(XK_LEFT) {
            Some(-1)
        } else if is(XK_DOWN) {
            Some(3)
        } else if is(XK_UP) {
            Some(-3)
        } else {
            None
        };
        if let Some(d) = delta {
            let (target_win, hovered) = {
                let Some(fly) = self.flyout.as_mut() else { return true };
                fly.step_keyboard(&self.x.conn, &mut self.renderer, d);
                (fly.target, fly.hovered)
            };
            if let Some((layout, slot)) = hovered {
                self.preview_flyout_slot(target_win, layout, slot);
            }
            return true;
        }
        // Digits 1..=6 jump straight to layout card 1..6 (pressing again cycles its slots).
        for idx in 0..6u32 {
            if is(0x31 + idx) {
                let (target_win, hovered) = {
                    let Some(fly) = self.flyout.as_mut() else { return true };
                    fly.jump_layout(&self.x.conn, &mut self.renderer, idx as usize);
                    (fly.target, fly.hovered)
                };
                if let Some((layout, slot)) = hovered {
                    self.preview_flyout_slot(target_win, layout, slot);
                }
                return true;
            }
        }
        true
    }

    fn apply_flyout_pick(&mut self, win: Window, layout: LayoutId, slot: usize) {
        let Some(tp) = TilePlacement::from_layout(layout, slot) else { return };
        let Some(monitor) = self.clients.get(&win).map(|c| self.monitor_of(c.outer)) else { return };
        self.activate(win);
        self.snap_tile(win, tp, monitor, true);
    }

    fn snap_key(&mut self, win: Window, dir: Dir) {
        self.with_motion(None, |wm| wm.snap_key_now(win, dir));
    }

    fn snap_key_now(&mut self, win: Window, dir: Dir) {
        let Some(c) = self.clients.get(&win).filter(|c| c.kind.framed() && !c.state.fullscreen) else { return };
        match snap::step(c.place(), dir) {
            Step::Nothing => {}
            Step::Minimize => {
                if c.can_minimize() {
                    self.minimize(win);
                }
            }
            Step::Restore => self.restore(win),
            Step::Maximize => self.set_state(win, |s| (s.max_h, s.max_v) = (true, true)),
            Step::Zone { zone, shift } => {
                let mut order: Vec<usize> = (0..self.monitors.len()).collect();
                order.sort_by_key(|&i| (self.monitors[i].x, self.monitors[i].y));
                let here = self.monitor_of(c.outer);
                let at = order.iter().position(|&i| i == here).unwrap_or(0) as i32;
                let next = (at + shift).rem_euclid(order.len() as i32) as usize;
                self.snap_to(win, zone, order[next]);
            }
        }
    }

    /// Super+Shift+Left/Right: carry `win` to the monitor `delta` places away (left to right,
    /// wrapping). The floating geometry keeps its place and size relative to the workarea, clamped
    /// into the new one; a maximized, snapped or fullscreen window takes that state along, since its
    /// frame follows the monitor of the floating geometry.
    pub fn move_to_monitor(&mut self, win: Window, delta: i32) {
        self.with_motion(None, |wm| wm.move_to_monitor_now(win, delta));
    }

    fn move_to_monitor_now(&mut self, win: Window, delta: i32) {
        let Some(c) = self.clients.get(&win).filter(|c| c.kind.framed()) else { return };
        let Some((_, to)) = geom::monitor_step(&self.monitors, c.outer, delta) else { return };
        let e = self.renderer.metrics.extents(c.decorated(), false);
        let (w, h) = e.outer_size(c.float.w, c.float.h);
        let outer = Rect::new(c.float.x, c.float.y, w, h);
        let from_area = self.workarea_of(outer);
        let to_area = self.workarea_in(self.monitors[to]);
        if self.monitor_of(outer) == to && self.monitor_of(c.outer) == to {
            return;
        }
        let normal = c.is_normal();
        let o = geom::transfer_rect(outer, from_area, to_area);
        let (iw, ih) = if (o.w, o.h) == (w, h) { (c.float.w, c.float.h) } else { e.inner_size(o.w, o.h) };
        if let Some(c) = self.clients.get_mut(&win) {
            c.float = Rect::new(o.x, o.y, iw, ih);
        }
        self.apply_geometry(win, false);
        self.write_restore(win);
        if normal {
            self.remember(win);
        }
    }

    pub fn run_key(&mut self, action: Action) {
        let win = key_target(self.focus, &self.clients);
        match (action, win) {
            (Action::ShowDesktop, _) => self.showing_desktop(!self.showing_desktop),
            (Action::Desktop(n), _) => {
                if let Some(d) = self.desktop.checked_add_signed(n) {
                    self.switch_desktop(d);
                }
            }
            (Action::Close, Some(w)) => self.close(w),
            // The desktop, the taskbar or nothing has the keyboard: ask how to leave instead.
            (Action::Close, None) => self.open_shutdown_dialog(),
            (Action::Snap(dir), Some(w)) => self.snap_key(w, dir),
            (Action::SnapLayouts, Some(w)) => {
                if self.flyout.is_some() {
                    self.close_flyout();
                } else {
                    self.open_flyout(w, true);
                }
            }
            (Action::MoveMonitor(delta), Some(w)) => self.move_to_monitor(w, delta),
            (Action::Menu, Some(w)) => {
                let r = self.clients[&w].inner();
                self.open_menu(w, (r.x, r.y));
            }
            _ => {}
        }
    }

    /// Alt+F4 with no window of its own focused: start the Shut Down box, detached and reaped.
    pub fn open_shutdown_dialog(&mut self) {
        let now = Instant::now();
        if self.shutdown_dialog_at.is_some_and(|t| now.duration_since(t) < SHUTDOWN_DIALOG_DEBOUNCE) {
            return;
        }
        self.shutdown_dialog_at = Some(now);
        // The key that got us here may still hold the keyboard the new window needs.
        let _ = self.x.conn.ungrab_keyboard(CURRENT_TIME);
        let _ = self.x.conn.flush();
        launch_shutdown_dialog();
    }

    pub fn open_menu(&mut self, win: Window, at: (i32, i32)) {
        let Some(c) = self.clients.get(&win).filter(|c| c.kind.framed() && !c.state.fullscreen) else { return };
        if self.menu.is_some() || self.drag.is_some() {
            return;
        }
        let can = menu::Can {
            restore: !c.is_normal(),
            minimize: c.can_minimize(),
            maximize: c.can_maximize() && !c.state.maximized(),
            above: c.state.above,
        };
        // The key or click that got us here still holds a grab the menu needs for itself.
        let _ = self.x.conn.ungrab_keyboard(CURRENT_TIME);
        let _ = self.x.conn.ungrab_pointer(CURRENT_TIME);
        let _ = self.x.conn.sync();
        self.menu = menu::Open::start(win, can, at, self.renderer.metrics.scale);
    }

    /// The menu thread is done.
    pub fn menu_done(&mut self) {
        let Some((win, choice)) = self.menu.take().and_then(menu::Open::finish) else { return };
        match choice {
            Choice::Restore => self.restore(win),
            Choice::Minimize => self.minimize(win),
            Choice::Maximize => self.set_state(win, |s| (s.max_h, s.max_v) = (true, true)),
            Choice::Above => self.set_state(win, |s| {
                s.above = !s.above;
                s.below = false;
            }),
            Choice::Close => self.close(win),
        }
    }

    /// Keep the invisible resize ring with its frame, or away when there is nothing to resize.
    pub fn update_grip(&mut self, win: Window) {
        let ring = |c: &Client| self.renderer.metrics.ring_rect(c.outer);
        let Some(c) = self.clients.get(&win) else { return };
        let want = wants_grip_on(c, &self.monitors).then(|| ring(c));
        if want == c.grip_at {
            return;
        }
        let conn = &self.x.conn;
        if let Some(r) = want {
            let aux = ConfigureWindowAux::new().x(r.x).y(r.y).width(r.w as u32).height(r.h as u32);
            let _ = conn.configure_window(c.grip, &aux);
        }
        let _ = match (c.grip_at, want) {
            (None, Some(_)) => conn.map_window(c.grip),
            (Some(_), None) => conn.unmap_window(c.grip),
            _ => conn.no_operation(),
        };
        if let Some(c) = self.clients.get_mut(&win) {
            c.grip_at = want;
        }
    }

    // -----------------------------------------------------------------------------------------
    // Selective compositing
    // -----------------------------------------------------------------------------------------

    /// Only clients with a frame counter can match by their children, so only those are watched.
    pub fn watch_children(&self, win: Window) {
        let Some(c) = self.clients.get(&win) else { return };
        let mut mask = EventMask::PROPERTY_CHANGE | EventMask::FOCUS_CHANGE;
        if !c.counters.is_empty() {
            mask |= EventMask::SUBSTRUCTURE_NOTIFY;
        }
        let _ = self.x.conn.change_window_attributes(win, &ChangeWindowAttributesAux::new().event_mask(mask));
    }

    /// Follow the frame counter of a managed client.
    pub fn watch_frames(&mut self, win: Window) {
        if let Some(c) = self.clients.get(&win) {
            self.sync.watch(&self.x.conn, win, &c.counters, Instant::now());
        }
    }

    /// Follow the frame counter of a window somebody else looks after: a menu, a tooltip, an embedded one.
    pub fn watch_unmanaged(&mut self, win: Window) {
        let setup = self.x.conn.setup();
        let own = win & !setup.resource_id_mask == setup.resource_id_base;
        if !own && !self.clients.contains_key(&win) {
            let counters = self.x.read_counters(win);
            self.sync.watch(&self.x.conn, win, &counters, Instant::now());
        }
    }

    /// Clear an active resize sync wait when the client's sync counter or protocol changes.
    pub fn clear_resize_sync(&mut self, win: Window) {
        if let Some(d) = self.drag.as_mut().filter(|d| d.sync_wait.is_some_and(|w| w.win == win)) {
            d.sync_wait = None;
        }
    }

    /// A frame counter moved: show the finished frame or let it settle, then decide when the client may go on.
    pub fn counter_moved(&mut self, win: Window, value: i64, now: Instant) {
        if let Some(d) = self.drag.as_mut() {
            if d.sync_wait.is_some_and(|w| w.satisfied_by(win, value)) {
                d.sync_wait = None;
            }
        }
        let redirect = self.clients.get_mut(&win).and_then(|c| c.redirect.as_mut());
        let redirected = redirect.is_some();
        let shown_by = redirect.and_then(|r| {
            r.counter(&self.x.conn, value, now);
            r.shown_by()
        });
        self.sync.finished(win, value, redirected, shown_by, now);
    }

    /// An undecorated window exactly as large as its monitor: a game in borderless mode.
    fn covers_monitor(&self, c: &Client) -> bool {
        covers_monitor_on(c, &self.monitors)
    }

    /// Undecorated normal window sized to fill a whole monitor (borderless fullscreen games that
    /// omit `_NET_WM_STATE_FULLSCREEN`, e.g. SDL2 borderless windowed mode).
    fn is_borderless_fullscreen(&self, c: &Client) -> bool {
        is_borderless_fullscreen_on(c, &self.monitors)
    }

    /// `None` = direct drawing. Otherwise the embedded children that fill the client.
    fn wants_redirect(&self, c: &Client) -> Option<Vec<Window>> {
        let mut facts = Facts {
            shown: c.shown && c.client_mapped,
            normal: c.kind == WinType::Normal,
            fullscreen: c.state.fullscreen || self.covers_monitor(c),
            bypass: c.bypass,
            listed: c.listed,
            sync_counter: !c.counters.is_empty(),
            full_child: true,
        };
        // Children are only looked up when everything else already fits.
        let auto = self.conf.selective_composite_auto;
        if !composite::wanted(auto, facts) {
            return None;
        }
        let r = c.inner();
        let children = self.x.full_children(c.win, (r.w, r.h));
        facts.full_child = !children.is_empty();
        composite::wanted(auto, facts).then_some(children)
    }

    /// Decide again for every client something relevant happened to.
    pub fn settle_redirects(&mut self) {
        for win in std::mem::take(&mut self.recheck) {
            let Some(c) = self.clients.get(&win) else { continue };
            let Some(children) = self.wants_redirect(c) else {
                self.drop_redirect(win);
                continue;
            };
            let new = if c.redirect.is_none() {
                let copy_first = self.conf.prefers_copy(&c.instance, &c.class, self.vendor_gpu);
                self.engine.engage(
                    &self.x, win, c.frame, c.inner_in_frame(), self.sync.state(win), Instant::now(), copy_first,
                )
            } else {
                None
            };
            let engaged = new.is_some();
            if let Some(c) = self.clients.get_mut(&win) {
                c.redirect = new.or(c.redirect.take());
                if let Some(r) = c.redirect.as_mut() {
                    r.set_embedded(!children.is_empty());
                    if r.mode == Mode::Manual && !children.is_empty() {
                        self.x.stop_clears(win, &children);
                    }
                }
            }
            if engaged {
                self.pop_in(win);
            }
        }
    }

    /// The open pop-in (scale 0.94 to 1 and a fade) of a window that just opened and is now shown
    /// through OpenGL. Every other window, and every window once it has been open for a moment, simply
    /// shows: nothing here ever holds back a frame or starts a timer for them.
    fn pop_in(&mut self, win: Window) {
        let now = Instant::now();
        self.opening.retain(|_, at| now.saturating_duration_since(*at) < Duration::from_secs(1));
        if self.opening.remove(&win).is_none() {
            return;
        }
        let Some(c) = self.clients.get(&win).filter(|c| self.may_glide(c)) else { return };
        if c.redirect.as_ref().and_then(|r| r.backend()) != Some(composite::Backend::Glx) {
            return;
        }
        if self.physics.appear(win, c.outer, now) {
            self.show_appearance(win, Appearance::at(0.0));
        }
    }

    /// Draw a window shown through OpenGL at `a` (a no-op for every other window).
    fn show_appearance(&mut self, win: Window, a: Appearance) {
        if let Some(r) = self.clients.get_mut(&win).and_then(|c| c.redirect.as_mut()) {
            r.set_appearance(&self.x.conn, a.scale, a.alpha);
        }
    }

    /// Let a client draw straight to the screen again, effective at once.
    pub fn drop_redirect(&mut self, win: Window) {
        if let Some(r) = self.clients.get_mut(&win).and_then(|c| c.redirect.take()) {
            r.release(&self.x.conn);
            let _ = self.x.conn.flush();
        }
    }

    /// Tell a sync-capable client about the coming resize so it synchronizes its next rendered
    /// frame with the new size (and, during interactive resize, paces the next configure until the
    /// client acknowledges or `RESIZE_SYNC_TIMEOUT` elapses).
    fn announce_resize(&mut self, win: Window) {
        let now = Instant::now();
        let Some((v, ext)) = (|| -> Option<(i64, bool)> {
            let c = self.clients.get_mut(&win).filter(|c| c.protocols.sync && c.shown && c.client_mapped)?;
            if let Some(r) = c.redirect.as_mut().filter(|r| r.follows_sync()) {
                let req = r.resize_request(now)?;
                self.sync.note_sync_request(win, req.0, now);
                Some(req)
            } else {
                self.sync.resize_request(win, now, RESIZE_SYNC_TIMEOUT)
            }
        })() else {
            return;
        };
        let time = self.server_time();
        let data = [v as u32, (v >> 32) as u32, u32::from(ext)];
        self.send_protocol(win, self.x.atoms._NET_WM_SYNC_REQUEST, time, data);
        if let Some(d) = self.drag.as_mut() {
            let matches_drag = d.win == win || (d.sync_wait.is_none() && self.glued.iter().any(|p| p.win == win));
            if matches!(d.op, DragOp::Resize(_)) && matches_drag {
                d.sync_wait = Some(SyncWait { win, target: v, extended: ext, sent_at: now });
            }
        }
    }

    // -----------------------------------------------------------------------------------------
    // Timers
    // -----------------------------------------------------------------------------------------

    /// Ignore `_NFUA_APP_STARTING` root cursor changes so the pointer stays a crisp arrow
    /// instead of flashing an animated loading cursor on every menu/app launch.
    pub fn on_app_starting(&mut self, _timeout_ms: u32) {
        self.clear_app_starting();
    }

    /// Restore the crisp default arrow on the root window when app startup finishes or times out.
    pub fn clear_app_starting(&mut self) {
        if self.app_starting_until.take().is_some() {
            self.cursors.set_root_cursor(&self.x.conn, CursorKind::Arrow);
        }
    }

    /// Keep the scratch MIT-SHM surface warm while drags, glides, or UI overlays are active, and
    /// arm/bump the 2 s idle release grace timer.
    pub fn sync_shm_idle(&mut self, now: Instant, saw_activity: bool) {
        if !self.renderer.is_shm_allocated() {
            self.shm_idle_at = None;
            return;
        }
        let active = self.drag.is_some()
            || self.physics.is_active()
            || self.flyout.is_some()
            || self.max_hover_due.is_some();
        if active || saw_activity {
            self.shm_idle_at = Some(now + SHM_IDLE_GRACE);
        } else {
            self.shm_idle_at.get_or_insert(now + SHM_IDLE_GRACE);
        }
    }

    /// When [`Self::tick`] has something to do next.
    pub fn next_deadline(&self) -> Option<Instant> {
        let of_client = |c: &Client| {
            let ping = if let Life::Asked(at) = c.life { Some(at + PING_TIMEOUT) } else { None };
            let frame = c.redirect.as_ref().and_then(|r| r.due());
            ping.into_iter().chain(frame).min()
        };
        self.clients
            .values()
            .filter_map(of_client)
            .chain(self.memory.due())
            .chain(self.sync.due())
            .chain(self.app_starting_until)
            .chain(self.max_hover_due.map(|(_, t)| t))
            .chain(self.flyout_leave_due)
            .chain(self.shm_idle_at)
            .chain(self.physics.next_frame())
            .min()
    }

    /// A child process exited (SIGCHLD): collect finished helpers right away, no zombies.
    pub fn reap_children(&mut self) {
        self.hung_dialogs.reap();
    }

    pub fn tick(&mut self, now: Instant) {
        if self.app_starting_until.is_some_and(|u| u <= now) {
            self.clear_app_starting();
        }
        if let Some((w, due)) = self.max_hover_due {
            if due <= now {
                self.max_hover_due = None;
                if self.hover == Some((w, Button::Maximize)) && self.drag.is_none() && self.pressed.is_none() {
                    self.open_flyout(w, false);
                }
            }
        }
        if self.flyout_leave_due.is_some_and(|due| due <= now) {
            self.close_flyout();
        }
        if self.physics.next_frame().is_some_and(|t| t <= now) {
            self.motion_tick(now);
        }
        let mut hung = Vec::new();
        for c in self.clients.values_mut() {
            if let Some(r) = c.redirect.as_mut() {
                if let Some(serial) = r.tick(&self.x.conn, now) {
                    self.sync.shown(c.win, serial, now);
                }
            }
            if matches!(c.life, Life::Asked(at) if at + PING_TIMEOUT <= now) {
                hung.push(c.win);
            }
        }
        self.sync.answer(&self.x, now);
        for w in hung {
            self.set_life(w, Life::Hung);
        }
        self.hung_dialogs.reap();
        self.memory.save_if_due(now);
        if self.shm_idle_at.is_some_and(|due| due <= now)
            && self.drag.is_none()
            && !self.physics.is_active()
            && self.flyout.is_none()
            && self.max_hover_due.is_none()
        {
            self.renderer.idle(&self.x.conn);
            self.shm_idle_at = None;
        } else {
            self.sync_shm_idle(now, self.physics.is_active());
        }
    }

    // -----------------------------------------------------------------------------------------
    // Window physics
    // -----------------------------------------------------------------------------------------

    /// Run `f` with geometry changes gliding (when `window_physics` is on). `throw` is the release
    /// speed of a drag for the spring that starts.
    pub(crate) fn with_motion<R>(&mut self, throw: Option<(f64, f64)>, f: impl FnOnce(&mut Self) -> R) -> R {
        let was = std::mem::replace(&mut self.motion, self.physics.enabled());
        self.throw = throw;
        let r = f(self);
        self.motion = was;
        self.throw = None;
        r
    }

    /// Whether a window may glide at all: a framed, shown, non-fullscreen client that the user does not
    /// hold. Fullscreen windows, the desktop, docks and anything unmanaged (menus, tooltips, the start
    /// menu) are always placed at once.
    fn may_glide(&self, c: &Client) -> bool {
        c.kind.framed()
            && !c.kind.is_shell()
            && !c.state.fullscreen
            && !c.state.hidden
            && c.shown
            && !self.is_borderless_fullscreen(c)
            && self.drag.is_none_or(|d| d.win != c.win)
    }

    /// The frame to show now on the way to `goal`, or `None` = straight to `goal`. Starts a glide for a
    /// user transition ([`Self::with_motion`]), moves the target of one in flight, or stops it for
    /// good when the window may no longer glide (fullscreen, minimized, grabbed).
    fn motion_frame(&mut self, win: Window, goal: Rect) -> Option<Rect> {
        let c = self.clients.get(&win)?;
        let may = self.may_glide(c);
        let from = c.outer;
        let area = self.workarea_of(goal);
        let throw = self.throw.take();
        let want_bounds = motion_bounds_for(self.physics.mode(), throw.is_some(), goal, area);
        if self.physics.contains(win) {
            if !may {
                self.physics.cancel(win);
                self.show_appearance(win, Appearance::SHOWN);
                return None;
            }
            if !self.motion && self.physics.only_appearing(win) {
                self.physics.place(win, goal);
                return None;
            }
            if let Some(v) = throw {
                self.physics.animate(win, from, goal, Some(v), Instant::now());
            } else {
                self.physics.retarget(win, goal);
            }
            self.physics.set_bounds(win, want_bounds);
            return self.physics.current(win);
        }
        if !self.motion || !may || from.w <= 0 || from.h <= 0 || from == goal {
            return None;
        }
        if !self.physics.animate(win, from, goal, throw, Instant::now()) {
            return None;
        }
        // Soft bounce only on throws or Elastic transitions whose target lies inside `area`.
        self.physics.set_bounds(win, want_bounds);
        self.physics.current(win)
    }

    /// One frame of every glide: move the frames, and finish the ones that came to rest exactly on
    /// their geometry (with the work a glide skips on every frame: restore rect, redirect check).
    pub fn motion_tick(&mut self, now: Instant) {
        let mut settled = std::mem::take(&mut self.settled_ids);
        let mut moving = std::mem::take(&mut self.motion_ids);
        settled.clear();
        moving.clear();
        self.physics.step(now, &mut settled);
        moving.extend(self.clients.keys().copied().filter(|w| self.physics.contains(*w)));
        for &w in &moving {
            self.apply_geometry(w, false);
            if let Some(a) = self.physics.body(w).filter(|b| b.appear.is_some()).map(physics::Body::appearance) {
                self.show_appearance(w, a);
            }
        }
        for &w in &settled {
            self.motion_done(w);
        }
        self.settled_ids = settled;
        self.motion_ids = moving;
    }

    /// A glide ended (came to rest or was cut short): exact geometry and the deferred work.
    fn motion_done(&mut self, win: Window) {
        self.physics.cancel(win);
        self.show_appearance(win, Appearance::SHOWN);
        self.apply_geometry(win, false);
        let Some(c) = self.clients.get(&win) else { return };
        if c.listed || !c.counters.is_empty() {
            self.recheck.insert(win);
        }
        if c.is_snapped() {
            self.write_restore(win);
        }
    }

    /// Stop a glide because the user grabbed the window: a floating window stays where it is shown
    /// (its floating geometry becomes that frame), while a snapped or maximized window holds in
    /// place at `at` without teleporting to the final target until dragged or released. Returns the
    /// floating geometry from before.
    fn stop_motion_for_drag(&mut self, win: Window) -> Option<Rect> {
        let at = self.physics.cancel(win)?;
        self.show_appearance(win, Appearance::SHOWN);
        let c = self.clients.get_mut(&win)?;
        let before = c.float;
        if !c.is_snapped() && !c.state.maximized() {
            let (w, h) = c.extents.inner_size(at.w, at.h);
            c.float = Rect::new(at.x, at.y, w.max(1), h.max(1));
            self.apply_geometry(win, false);
        }
        Some(before)
    }

    /// The `window_physics` setting changed; switching off puts every gliding window in place now.
    pub fn set_physics(&mut self, mode: PhysicsMode) {
        if mode == self.physics.mode() {
            return;
        }
        let mut ended = std::mem::take(&mut self.settled_ids);
        ended.clear();
        self.physics.set_mode(mode, &mut ended);
        for &w in &ended {
            self.motion_done(w);
        }
        self.settled_ids = ended;
    }

    // -----------------------------------------------------------------------------------------
    // Configuration
    // -----------------------------------------------------------------------------------------

    pub fn set_config(&mut self, conf: WmConfig) {
        if conf == self.conf {
            return;
        }
        let old = std::mem::replace(&mut self.conf, conf);
        if old.titlebar_height != self.conf.titlebar_height {
            let scale = self.renderer.metrics.scale;
            self.renderer.set_metrics(self.metrics_at(scale));
            self.refit_all();
        }
        if old.snap_gap_px != self.conf.snap_gap_px {
            self.refit_all();
        }
        self.apply_inputs(
            old.key_bindings != self.conf.key_bindings,
            old.raw_input_hooks != self.conf.raw_input_hooks,
        );
        if old.workspaces != self.conf.workspaces {
            self.set_desktop_count(self.conf.workspaces);
        }
        if old.composite_backend != self.conf.composite_backend {
            self.engine.set_choice(self.conf.composite_backend);
            // Redirected again with the new one when the list below is looked at.
            for w in self.list.clone() {
                self.drop_redirect(w);
            }
        }
        for c in self.clients.values_mut() {
            c.listed = self.conf.wants_composite(&c.instance, &c.class);
        }
        self.recheck.extend(&self.list);
    }

    /// Decoration sizes at `scale` with the title height and the frame look of the settings.
    fn metrics_at(&self, scale: f32) -> Metrics {
        Metrics::new(scale, self.conf.titlebar_height)
            .with_look(self.look.button_side, self.look.corner_radius)
            .with_style(self.look.button_style)
    }

    /// Read the frame look and the theme again and show them on every frame at once: corner shapes,
    /// button side, title placement, colours. Returns whether the frame look changed.
    pub fn reload_look(&mut self) -> bool {
        self.reload_requested = false;
        self.apply_look(FrameLook::current())
    }

    /// Show `look` on every frame (theme colours are read again in any case).
    pub fn apply_look(&mut self, look: FrameLook) -> bool {
        let changed = look != self.look;
        self.look = look;
        let effective = effective_physics_mode(look.window_physics, reduce_motion_enabled());
        let physics_changed = effective != self.physics.mode();
        self.set_physics(effective);
        let metrics = self.metrics_at(self.renderer.metrics.scale);
        if metrics != self.renderer.metrics {
            self.renderer.set_metrics(metrics);
            // Hover and press point at buttons that may sit elsewhere now.
            self.hover = None;
            self.pressed = None;
        }
        self.renderer.reload_theme(look.accent_surfaces);
        self.repaint_all();
        for w in self.list.clone() {
            self.update_shape(w);
        }
        changed || physics_changed
    }

    /// The display scale changed: new decoration sizes, icons and cursors.
    pub fn set_scale(&mut self, scale: f32) {
        let scale = scale.max(1.0);
        if scale == self.renderer.metrics.scale {
            return;
        }
        self.renderer.set_metrics(self.metrics_at(scale));
        self.cursors.release(&self.x.conn);
        self.cursors = CursorManager::new(&self.x.conn, self.x.screen, scale);
        self.cursors.set_root_arrow(&self.x.conn);
        for w in self.list.clone() {
            self.refresh_icon(w);
        }
        self.refit_all();
        self.repaint_all();
    }

    pub fn refresh_icon(&mut self, win: Window) {
        if let Some(c) = self.clients.get_mut(&win).filter(|c| c.kind.framed()) {
            c.icon = self.x.read_icon(win, self.renderer.metrics.icon as u32).map(Arc::new);
        }
    }

    /// Whether a non-shell, non-hidden fullscreen client is currently on the active desktop.
    pub fn fullscreen_active(&self) -> bool {
        self.fullscreen_active
            .unwrap_or_else(|| has_active_fullscreen(&self.clients, self.desktop, &self.monitors))
    }

    /// Publish root `_NFUA_FULLSCREEN_ACTIVE` (`1` or `0`) whenever the fullscreen state changes.
    pub fn update_fullscreen_active(&mut self) {
        let active = has_active_fullscreen(&self.clients, self.desktop, &self.monitors);
        if self.fullscreen_active != Some(active) {
            self.fullscreen_active = Some(active);
            self.x
                .set_cardinals(self.x.root, self.x.atoms._NFUA_FULLSCREEN_ACTIVE, &[u32::from(active)]);
        }
    }
}

/// Pure predicate backing root `_NFUA_FULLSCREEN_ACTIVE`: true when any non-shell, non-hidden
/// client on `desktop` has `state.fullscreen == true` or is a borderless normal window covering a
/// whole monitor.
pub fn has_active_fullscreen(clients: &HashMap<Window, Client>, desktop: u32, monitors: &[Rect]) -> bool {
    clients.values().any(|c| {
        !c.kind.is_shell()
            && !c.state.hidden
            && c.on_desktop(desktop)
            && (c.state.fullscreen || is_borderless_fullscreen_on(c, monitors))
    })
}

/// An X rectangle from ours.
fn x_rect(r: Rect) -> Rectangle {
    Rectangle { x: r.x as i16, y: r.y as i16, width: r.w.max(0) as u16, height: r.h.max(0) as u16 }
}

pub fn buttons_of(c: &Client) -> Buttons {
    Buttons { minimize: c.can_minimize(), maximize: c.can_maximize() }
}

/// Managed transient parents of `win`, nearest first. Stops at unknown parents and cycles.
pub fn transient_ancestors(clients: &HashMap<Window, Client>, win: Window) -> Vec<Window> {
    let mut out = Vec::new();
    let mut cur = win;
    while let Some(p) = clients.get(&cur).and_then(|c| c.transient_for) {
        if p == win || out.contains(&p) || !clients.contains_key(&p) {
            break;
        }
        out.push(p);
        cur = p;
    }
    out
}

/// Minimized managed ancestors that would keep the transient `win` from showing.
pub fn hidden_ancestors(clients: &HashMap<Window, Client>, win: Window) -> Vec<Window> {
    transient_ancestors(clients, win).into_iter().filter(|p| clients[p].state.hidden).collect()
}

/// An undecorated window exactly as large as one of `monitors`.
pub fn covers_monitor_on(c: &Client, monitors: &[Rect]) -> bool {
    !c.decorated() && monitors.contains(&c.outer)
}

/// Undecorated normal window that fills a whole monitor: a borderless fullscreen game without
/// `_NET_WM_STATE_FULLSCREEN`. A smaller undecorated window (windowed borderless) is never one.
/// A mapped client that never drew shows nothing but the stale screen it was mapped over (no
/// background of its own: games, GL / Vulkan surfaces). The server copies a window's contents along
/// with every move, so moving it on screen — e.g. one title bar up when it drops its decorations or
/// goes fullscreen right after the map — would show the whole desktop under it jumped by that much,
/// with a ghost band of the old picture where it grew. Drawn windows and pure resizes in place are fine.
fn stale_pixels_would_move(c: &Client, from: (i32, i32), to: (i32, i32)) -> bool {
    c.unpainted != x11rb::NONE && c.shown && c.client_mapped && c.redirect.is_none() && from != to
}

/// Paint the whole of `win` black, as its first frame would. Same as a black background pixel.
fn fill_black(conn: &impl x11rb::connection::Connection, win: Window) {
    let Ok(gc) = conn.generate_id() else { return };
    if conn.create_gc(gc, win, &CreateGCAux::new().foreground(0).graphics_exposures(0)).is_ok() {
        let all = Rectangle { x: 0, y: 0, width: u16::MAX, height: u16::MAX };
        let _ = conn.poly_fill_rectangle(win, gc, &[all]);
        let _ = conn.free_gc(gc);
    }
}

pub fn is_borderless_fullscreen_on(c: &Client, monitors: &[Rect]) -> bool {
    !c.kind.is_shell() && c.kind == WinType::Normal && !c.state.hidden && covers_monitor_on(c, monitors)
}

/// Whether the user may drag `c` around: anything but real fullscreen and shell windows. Title-less
/// and borderless windows included.
pub fn may_move(c: &Client) -> bool {
    !c.state.fullscreen && !c.kind.is_shell()
}

/// The user is moving `win` right now (past the click threshold).
pub fn user_moving(drag: Option<&Drag>, win: Window) -> bool {
    drag.is_some_and(|d| d.win == win && d.began && d.op == DragOp::Move)
}

/// Modifier combinations of the Alt + left drag grab: Alt alone, with Caps Lock and / or Num Lock.
pub fn alt_drag_modifiers() -> [ModMask; 4] {
    let (alt, lock, num) = (ModMask::M1, ModMask::LOCK, ModMask::M2);
    [alt, alt | lock, alt | num, alt | lock | num]
}

/// A press that starts an Alt + left drag move: button 1 with Alt and no Shift / Ctrl / Super.
pub fn is_alt_drag_press(state: u16, button: u8) -> bool {
    let (shift, ctrl, alt, sup) = (
        u16::from(ModMask::SHIFT),
        u16::from(ModMask::CONTROL),
        u16::from(ModMask::M1),
        u16::from(ModMask::M4),
    );
    button == 1 && state & alt != 0 && state & (shift | ctrl | sup) == 0
}

/// The window keyboard actions work on: the focused client unless it belongs to the shell
/// (desktop, docks). `None` makes Alt+F4 open the Shut Down box.
pub fn key_target(focus: Option<Window>, clients: &HashMap<Window, Client>) -> Option<Window> {
    focus.filter(|w| clients.get(w).is_some_and(|c| !c.kind.is_shell()))
}

/// Key repeat of a held Alt+F4 starts the box only once.
const SHUTDOWN_DIALOG_DEBOUNCE: Duration = Duration::from_millis(700);

/// Program that shows the Shut Down box.
const SHUTDOWN_DIALOG_APP: &str = "nfua-taskbar";

/// Command line of the Shut Down box: `NFUA_WM_SHUTDOWN_CMD` (words split on blanks, for tests),
/// else `nfua-taskbar` next to this program (also its development name `nfua-taskbar-rs`), else the
/// first `nfua-taskbar` on `PATH`. `None` when there is none: this program is never started in its place.
pub fn shutdown_dialog_argv(
    override_cmd: Option<&str>,
    exe: Option<&std::path::Path>,
    path_var: Option<&std::ffi::OsStr>,
) -> Option<Vec<std::ffi::OsString>> {
    use std::ffi::OsString;
    if let Some(words) = override_cmd.map(str::split_whitespace) {
        let argv: Vec<OsString> = words.map(OsString::from).collect();
        return (!argv.is_empty()).then_some(argv);
    }
    let runnable = |p: &std::path::Path| {
        use std::os::unix::fs::PermissionsExt as _;
        std::fs::metadata(p).is_ok_and(|m| m.is_file() && m.permissions().mode() & 0o111 != 0)
    };
    let sibling = exe.and_then(std::path::Path::parent).and_then(|dir| {
        [SHUTDOWN_DIALOG_APP, "nfua-taskbar-rs"].iter().map(|n| dir.join(n)).find(|p| runnable(p))
    });
    let found = sibling.or_else(|| {
        std::env::split_paths(path_var?).map(|d| d.join(SHUTDOWN_DIALOG_APP)).find(|p| runnable(p))
    })?;
    Some(vec![found.into_os_string(), OsString::from("--shutdown-dialog")])
}

/// Start the Shut Down box in its own session. `NFUA_WM_NO_SPAWN=1` only reports what would run.
pub fn launch_shutdown_dialog() -> Option<u32> {
    use std::os::unix::process::CommandExt as _;
    let over = std::env::var("NFUA_WM_SHUTDOWN_CMD").ok().filter(|v| !v.trim().is_empty());
    let exe = std::env::current_exe().ok();
    let path = std::env::var_os("PATH");
    let Some(argv) = shutdown_dialog_argv(over.as_deref(), exe.as_deref(), path.as_deref()) else {
        debug("shutdown dialog: no nfua-taskbar found");
        return None;
    };
    if std::env::var("NFUA_WM_NO_SPAWN").is_ok_and(|v| v == "1") {
        debug(&format!("shutdown dialog (not started): {argv:?}"));
        return None;
    }
    let mut cmd = std::process::Command::new(&argv[0]);
    cmd.args(&argv[1..])
        .stdin(std::process::Stdio::null())
        .stdout(std::process::Stdio::null())
        .stderr(std::process::Stdio::null());
    // SAFETY: setsid, sigemptyset and sigprocmask are async-signal-safe and only touch the child.
    unsafe {
        cmd.pre_exec(|| {
            // The WM blocks its signals for signalfd; the child must not inherit that.
            let mut none: libc::sigset_t = std::mem::zeroed();
            libc::sigemptyset(&mut none);
            libc::sigprocmask(libc::SIG_SETMASK, &none, std::ptr::null_mut());
            libc::setsid();
            Ok(())
        });
    }
    match nfua_common_rs::paths::spawn_reaped(&mut cmd) {
        Ok(pid) => Some(pid),
        Err(e) => {
            debug(&format!("shutdown dialog: {e}"));
            None
        }
    }
}

/// Whether a client gets the invisible resize ring around its frame.
///
/// Frameless (client-side decorated, `_MOTIF_WM_HINTS` decorations = 0) windows get it too: they
/// draw no border of their own the WM could grab. Snapped windows stay resizable; only full
/// maximize, fullscreen, shell windows, popups / splash / notifications (types that never get a
/// frame) and shaped windows go without.
pub fn wants_grip(c: &Client) -> bool {
    c.shown
        && c.kind.framed()
        && !c.kind.is_shell()
        && !c.state.maximized()
        && !c.state.fullscreen
        && c.can_resize()
        && !c.shaped
}

/// Whether `c` gets the invisible resize ring around its frame, also excluding borderless-fullscreen
/// windows covering a monitor so the ring never bleeds onto an adjacent monitor.
pub fn wants_grip_on(c: &Client, monitors: &[Rect]) -> bool {
    wants_grip(c) && !is_borderless_fullscreen_on(c, monitors)
}

/// Effective [`PhysicsMode`] after honoring `a11y.json`'s `reduce_motion` toggle.
pub fn effective_physics_mode(configured: PhysicsMode, reduce_motion: bool) -> PhysicsMode {
    if reduce_motion { PhysicsMode::Off } else { configured }
}

/// Edge-bounce bounds for a gliding frame: only applied for pointer throws or `Elastic` mode,
/// and only when `goal` fits completely inside `area` (never trapping off-screen restores).
pub fn motion_bounds_for(mode: PhysicsMode, has_throw: bool, goal: Rect, area: Rect) -> Option<Rect> {
    let goal_in_area = goal.x >= area.x
        && goal.y >= area.y
        && goal.right() <= area.right()
        && goal.bottom() <= area.bottom();
    ((has_throw || mode == PhysicsMode::Elastic) && goal_in_area).then_some(area)
}

/// Pure rule deciding whether `_NET_ACTIVE_WINDOW` must be demoted to urgency attention instead of
/// stealing focus or switching virtual desktops.
pub fn should_block_activate(
    source: u32,
    drag_active: bool,
    fullscreen_active: bool,
    allowed_over_fullscreen: bool,
) -> bool {
    drag_active || (source != 2 && fullscreen_active && !allowed_over_fullscreen)
}

fn reduce_motion_enabled() -> bool {
    if cfg!(test) {
        false
    } else {
        nfua_common_rs::a11y::load_from(&nfua_common_rs::a11y::a11y_file()).reduce_motion
    }
}

/// Diagnostics on stderr when `NFUA_WM_DEBUG` is set.
pub fn debug(msg: &str) {
    if std::env::var_os("NFUA_WM_DEBUG").is_some() {
        eprintln!("nfua-wm: {msg}");
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::client::{Motif, Protocols};
    use crate::geom::SizeHints;

    fn mock_client(win: Window, kind: WinType, desktop: Option<u32>, state: State) -> Client {
        Client {
            win,
            frame: 0,
            title: 0,
            grip: 0,
            grip_at: None,
            kind,
            state,
            motif: Motif::default(),
            hints: SizeHints::default(),
            protocols: Protocols::default(),
            input: true,
            name: String::new(),
            instance: String::new(),
            class: String::new(),
            transient_for: None,
            desktop,
            strut: None,
            float: Rect::default(),
            snap: None,
            tile: None,
            outer: Rect::default(),
            extents: Extents::NONE,
            orig_border: 0,
            shown: true,
            client_mapped: true,
            ignore_unmaps: 0,
            grabbed: false,
            shaped: false,
            listed: false,
            counters: Vec::new(),
            bypass: false,
            redirect: None,
            icon: None,
            life: Life::Fine,
            painted: None,
            rounding: Rounding::default(),
            unpainted: x11rb::NONE,
        }
    }

    #[test]
    fn frameless_resizable_windows_get_the_resize_ring() {
        // A client-side decorated window: no WM borders at all.
        let mut c = mock_client(1, WinType::Normal, Some(0), State::default());
        assert_eq!(c.extents, Extents::NONE);
        assert!(wants_grip(&c), "floating frameless window");
        c.snap = Some(crate::snap::Zone::Left);
        assert!(wants_grip(&c), "snapped windows stay resizable");
        c.snap = None;
        c.state.max_h = true;
        assert!(wants_grip(&c), "half maximized still has free edges");
        c.state.max_v = true;
        assert!(!wants_grip(&c), "maximized");
        c.state = State { fullscreen: true, ..State::default() };
        assert!(!wants_grip(&c), "fullscreen");
        c.state = State::default();
        c.shaped = true;
        assert!(!wants_grip(&c), "shaped");
        c.shaped = false;
        c.shown = false;
        assert!(!wants_grip(&c), "hidden");
        for kind in [WinType::Desktop, WinType::Dock, WinType::Splash, WinType::Popup] {
            assert!(!wants_grip(&mock_client(2, kind, None, State::default())), "{kind:?}");
        }
        let mut fixed = mock_client(3, WinType::Normal, Some(0), State::default());
        fixed.motif.resize = false;
        assert!(!wants_grip(&fixed), "not resizable");
    }

    #[test]
    fn alt_f4_closes_a_window_but_asks_how_to_leave_on_the_desktop() {
        let mut clients = HashMap::new();
        clients.insert(1, mock_client(1, WinType::Desktop, None, State::default()));
        clients.insert(2, mock_client(2, WinType::Dock, None, State::default()));
        clients.insert(3, mock_client(3, WinType::Normal, Some(0), State::default()));
        clients.insert(4, mock_client(4, WinType::Dialog, Some(0), State::default()));
        // A normal window or a dialog (the Shut Down box itself too) is closed.
        assert_eq!(key_target(Some(3), &clients), Some(3));
        assert_eq!(key_target(Some(4), &clients), Some(4));
        // Desktop, taskbar, nothing or a window that is gone: the Shut Down box opens.
        for focus in [Some(1), Some(2), None, Some(99)] {
            assert_eq!(key_target(focus, &clients), None, "{focus:?}");
        }
    }

    #[test]
    fn shutdown_dialog_command_is_found_and_never_this_program() {
        use std::ffi::{OsStr, OsString};
        use std::os::unix::fs::PermissionsExt as _;
        let words = |v: Option<Vec<OsString>>| v.map(|a| a.iter().map(|w| w.to_string_lossy().into_owned()).collect::<Vec<_>>());
        // Test override, split on blanks.
        assert_eq!(
            words(shutdown_dialog_argv(Some("/bin/echo  --shutdown-dialog"), None, None)),
            Some(vec!["/bin/echo".to_string(), "--shutdown-dialog".to_string()])
        );
        assert_eq!(shutdown_dialog_argv(Some("   "), None, None), None);

        let dir = std::env::temp_dir().join(format!("nfua-wm-sdlg-{}", std::process::id()));
        let _ = std::fs::remove_dir_all(&dir);
        let (bin, other) = (dir.join("bin"), dir.join("path"));
        std::fs::create_dir_all(&bin).unwrap();
        std::fs::create_dir_all(&other).unwrap();
        let exe = bin.join("nfua-wm");
        let put = |p: &std::path::Path| {
            std::fs::write(p, "#!/bin/sh\n").unwrap();
            std::fs::set_permissions(p, std::fs::Permissions::from_mode(0o755)).unwrap();
        };
        put(&exe);
        // Nothing installed: no command at all, never the window manager itself.
        assert_eq!(shutdown_dialog_argv(None, Some(&exe), Some(OsStr::new(""))), None);
        // On PATH.
        put(&other.join("nfua-taskbar"));
        let got = words(shutdown_dialog_argv(None, Some(&exe), Some(other.as_os_str()))).unwrap();
        assert_eq!(got, [other.join("nfua-taskbar").to_string_lossy().into_owned(), "--shutdown-dialog".into()]);
        // A file that cannot run does not count; the one next to this program wins over PATH.
        std::fs::write(bin.join("nfua-taskbar"), "").unwrap();
        let got = words(shutdown_dialog_argv(None, Some(&exe), Some(other.as_os_str()))).unwrap();
        assert_eq!(got[0], other.join("nfua-taskbar").to_string_lossy());
        put(&bin.join("nfua-taskbar"));
        let got = words(shutdown_dialog_argv(None, Some(&exe), Some(other.as_os_str()))).unwrap();
        assert_eq!(got[0], bin.join("nfua-taskbar").to_string_lossy());
        std::fs::remove_dir_all(&dir).unwrap();
    }

    #[test]
    fn fullscreen_active_tracks_non_shell_visible_clients_on_current_desktop() {
        let monitors = [Rect::new(0, 0, 1920, 1200)];
        let mut clients = HashMap::new();
        assert!(!has_active_fullscreen(&clients, 0, &monitors));

        // Shell windows (desktop / dock) never set fullscreen active.
        clients.insert(
            1,
            mock_client(1, WinType::Desktop, None, State { fullscreen: true, ..State::default() }),
        );
        clients.insert(
            2,
            mock_client(2, WinType::Dock, None, State { fullscreen: true, ..State::default() }),
        );
        assert!(!has_active_fullscreen(&clients, 0, &monitors));

        // Hidden (minimized) fullscreen client does not count.
        clients.insert(
            3,
            mock_client(
                3,
                WinType::Normal,
                Some(0),
                State { fullscreen: true, hidden: true, ..State::default() },
            ),
        );
        assert!(!has_active_fullscreen(&clients, 0, &monitors));

        // Fullscreen client on another desktop does not count on desktop 0, but counts on desktop 1.
        clients.insert(
            4,
            mock_client(4, WinType::Normal, Some(1), State { fullscreen: true, ..State::default() }),
        );
        assert!(!has_active_fullscreen(&clients, 0, &monitors));
        assert!(has_active_fullscreen(&clients, 1, &monitors));

        // Sticky fullscreen client counts on every desktop.
        clients.insert(
            5,
            mock_client(
                5,
                WinType::Normal,
                Some(2),
                State { fullscreen: true, sticky: true, ..State::default() },
            ),
        );
        assert!(has_active_fullscreen(&clients, 0, &monitors));
        assert!(has_active_fullscreen(&clients, 3, &monitors));
    }

    #[test]
    fn borderless_monitor_sized_game_layers_above_dock_and_sets_fullscreen_active() {
        let monitors = [Rect::new(0, 0, 1920, 1200)];
        let mut game = mock_client(10, WinType::Normal, Some(0), State::default());
        game.motif.decorated = false;
        game.outer = monitors[0];

        assert!(!game.decorated());
        assert_eq!(game.layer(true, true), crate::stack::Layer::Fullscreen);
        assert_eq!(game.layer(true, false), crate::stack::Layer::Normal);

        let mut clients = HashMap::new();
        clients.insert(10, game);
        assert!(has_active_fullscreen(&clients, 0, &monitors));
        // Decorated window of same outer size is NOT treated as borderless fullscreen.
        clients.get_mut(&10).unwrap().motif.decorated = true;
        assert!(!has_active_fullscreen(&clients, 0, &monitors));
    }

    /// Windowed borderless game: no title bar (motif decorations = 0), placed by
    /// itself (PPosition / USPosition), smaller than the monitor.
    fn windowed_borderless_game(win: Window, outer: Rect) -> Client {
        let mut game = mock_client(win, WinType::Normal, Some(0), State::default());
        game.motif.decorated = false;
        game.hints.positioned = true;
        game.hints.user_position = true;
        game.outer = outer;
        game.float = outer;
        game
    }

    #[test]
    fn windowed_borderless_game_is_never_locked_in_the_fullscreen_layer() {
        let monitors = [Rect::new(0, 0, 3840, 2160), Rect::new(3840, 0, 1920, 1080)];
        for outer in [
            Rect::new(200, 150, 1920, 1080),
            Rect::new(0, 0, 3840, 2100), // one dimension short of the monitor
            Rect::new(10, 0, 3840, 2160), // monitor-sized but shifted
            Rect::new(3840, 0, 1600, 900),
        ] {
            let game = windowed_borderless_game(10, outer);
            assert!(!game.decorated());
            assert!(!covers_monitor_on(&game, &monitors), "{outer:?}");
            assert!(!is_borderless_fullscreen_on(&game, &monitors), "{outer:?}");
            for on_top in [true, false] {
                assert_eq!(
                    game.layer(is_borderless_fullscreen_on(&game, &monitors), on_top),
                    crate::stack::Layer::Normal,
                    "{outer:?}"
                );
            }
            assert!(may_move(&game), "{outer:?} must stay draggable");
            let clients = HashMap::from([(10, game)]);
            assert!(!has_active_fullscreen(&clients, 0, &monitors), "{outer:?}");
        }
        // Exactly as large as the second monitor: borderless fullscreen there.
        let full = windowed_borderless_game(11, monitors[1]);
        assert!(is_borderless_fullscreen_on(&full, &monitors));
        // A minimized borderless-fullscreen game is no longer one.
        let mut hidden = windowed_borderless_game(11, monitors[1]);
        hidden.state.hidden = true;
        assert!(!is_borderless_fullscreen_on(&hidden, &monitors));
        // Real fullscreen windows and shell windows are not dragged; everything else is.
        let mut fs = windowed_borderless_game(12, monitors[0]);
        fs.state.fullscreen = true;
        assert!(!may_move(&fs));
        assert!(!may_move(&mock_client(13, WinType::Dock, None, State::default())));
        assert!(!may_move(&mock_client(14, WinType::Desktop, None, State::default())));
        assert!(may_move(&mock_client(15, WinType::Dialog, Some(0), State::default())));
        assert!(may_move(&mock_client(16, WinType::Utility, Some(0), State::default())));
        let mut maxed = mock_client(17, WinType::Normal, Some(0), State::default());
        (maxed.state.max_h, maxed.state.max_v) = (true, true);
        assert!(may_move(&maxed), "a maximized window is dragged out of maximize");
    }

    #[test]
    fn alt_left_drag_press_is_recognised_with_lock_keys_only() {
        let m = |mm: ModMask| u16::from(mm);
        let (alt, lock, num) = (m(ModMask::M1), m(ModMask::LOCK), m(ModMask::M2));
        assert!(is_alt_drag_press(alt, 1));
        assert!(is_alt_drag_press(alt | lock, 1));
        assert!(is_alt_drag_press(alt | num | lock, 1));
        // Button 1 already down in the state mask does not matter.
        assert!(is_alt_drag_press(alt | 0x100, 1));
        assert!(!is_alt_drag_press(0, 1));
        assert!(!is_alt_drag_press(alt, 3));
        assert!(!is_alt_drag_press(alt | m(ModMask::CONTROL), 1), "Ctrl+Alt is left to others");
        assert!(!is_alt_drag_press(alt | m(ModMask::SHIFT), 1));
        assert!(!is_alt_drag_press(alt | m(ModMask::M4), 1));
        // Every passively grabbed combination is accepted by the press filter.
        for mm in alt_drag_modifiers() {
            assert!(is_alt_drag_press(m(mm), 1), "{mm:?}");
        }
        assert!(crate::config::WmConfig::default().alt_drag, "on by default");
    }

    #[test]
    fn client_position_requests_do_not_fight_the_users_drag() {
        let drag = |win, op, began| Drag { began, ..Drag::new(win, op, (0, 0), Rect::default()) };
        assert!(user_moving(Some(&drag(7, DragOp::Move, true)), 7));
        assert!(!user_moving(Some(&drag(7, DragOp::Move, false)), 7), "not yet past the threshold");
        assert!(!user_moving(Some(&drag(7, DragOp::Move, true)), 8));
        assert!(!user_moving(Some(&drag(7, DragOp::Resize(ResizeEdges::new(false, true, false, true)), true)), 7));
        assert!(!user_moving(None, 7));
    }

    #[test]
    fn resize_pacing_coalesces_bursts() {
        let ms = Duration::from_millis;
        let t0 = Instant::now();
        let edges = ResizeEdges::new(false, true, false, true);
        let mut d = Drag::new(1, DragOp::Resize(edges), (0, 0), Rect::default());
        // The first resize goes out at once.
        assert!(d.may_apply(t0));
        d.note_geometry(t0, true);
        assert_eq!(d.wait_ms(t0), None);
        // A burst within 12 ms is held back as one pending resize.
        for step in [1, 4, 8, 11] {
            let now = t0 + ms(step);
            assert!(!d.may_apply(now), "{step} ms");
            d.note_geometry(now, false);
            assert!(d.pending);
        }
        assert_eq!(d.last_apply_at, Some(t0), "nothing sent during the burst");
        assert_eq!(d.wait_ms(t0 + ms(11)), Some(1));
        assert_eq!(d.wait_ms(t0 + ms(4)), Some(8));
        // After 12 ms the held-back size is due (what flush_pending_drag sends).
        let t12 = t0 + ms(RESIZE_PACE_MS);
        assert_eq!(d.wait_ms(t12), Some(0));
        assert!(d.pending && d.may_apply(t12));
        d.note_geometry(t12, true);
        assert!(!d.pending);
        assert_eq!((d.last_apply_at, d.wait_ms(t12)), (Some(t12), None));
    }

    #[test]
    fn move_pace_is_4_ms_and_resize_pace_stays_12_ms() {
        assert_eq!(MOVE_PACE, Duration::from_millis(4));
        assert_eq!(RESIZE_PACE, Duration::from_millis(12));
        let edges = ResizeEdges::new(false, true, false, true);
        assert_eq!(Drag::new(1, DragOp::Move, (0, 0), Rect::default()).pace(), MOVE_PACE);
        assert_eq!(Drag::new(1, DragOp::Resize(edges), (0, 0), Rect::default()).pace(), RESIZE_PACE);
    }

    #[test]
    fn first_move_past_the_threshold_goes_out_at_once() {
        let t0 = Instant::now();
        let m = Drag::new(1, DragOp::Move, (0, 0), Rect::default());
        assert_eq!(m.last_apply_at, None);
        assert!(m.may_apply(t0), "0 ms: no wait on the first pixel");
        assert_eq!(m.wait_ms(t0), None, "nothing held back, the loop does not wake early");
    }

    #[test]
    fn an_8000_hz_burst_of_moves_is_paced_at_4_ms() {
        let t0 = Instant::now();
        let mut m = Drag::new(1, DragOp::Move, (0, 0), Rect::default());
        // One second of an 8000 Hz mouse: a motion every 125 µs.
        let mut sent = 0;
        for i in 0..8000u64 {
            let now = t0 + Duration::from_micros(i * 125);
            let apply = m.may_apply(now);
            sent += usize::from(apply);
            m.note_geometry(now, apply);
        }
        // 250 Hz instead of 8000: 32x fewer configures (4000 Hz: 16x).
        assert_eq!(sent, 250);
        // The last motion (at 999.875 ms) is held back and wakes the loop within the pace.
        assert!(m.pending);
        let last = t0 + Duration::from_micros(7999 * 125);
        let wait = m.wait_ms(last).expect("held back");
        assert!((0..=MOVE_PACE_MS as i32).contains(&wait), "{wait}");
        // At the due time the held-back position goes out (flush_pending_drag).
        let due = m.last_apply_at.unwrap() + MOVE_PACE;
        assert_eq!(m.wait_ms(due), Some(0));
        assert!(m.may_apply(due));
        m.note_geometry(due, true);
        assert_eq!((m.pending, m.wait_ms(due)), (false, None));
    }

    #[test]
    fn a_4000_hz_burst_inside_the_pace_holds_back_only_the_newest_move() {
        let t0 = Instant::now();
        let mut m = Drag::new(1, DragOp::Move, (0, 0), Rect::default());
        m.note_geometry(t0, true);
        for us in [250, 500, 750, 1000, 2000, 3750] {
            let now = t0 + Duration::from_micros(us);
            assert!(!m.may_apply(now), "{us} µs");
            m.note_geometry(now, false);
        }
        assert_eq!(m.last_apply_at, Some(t0));
        assert_eq!(m.wait_ms(t0 + Duration::from_micros(250)), Some(4));
        assert_eq!(m.wait_ms(t0 + Duration::from_micros(3750)), Some(1), "rounded up, never early");
        assert!(m.may_apply(t0 + MOVE_PACE));
    }

    #[test]
    fn main_loop_sleeps_no_longer_than_the_held_back_drag() {
        let src = include_str!("lib.rs");
        assert!(src.contains("wm.next_drag_wait()"), "poll timeout follows the drag pace");
        assert!(src.contains("wm.flush_pending_drag()"), "held-back geometry goes out after the events");
        let body = include_str!("wm.rs");
        let body = body.split("pub fn flush_pending_drag(&mut self) {").nth(1).unwrap();
        let body = &body[..body.find("\n    }\n").unwrap()];
        assert!(body.contains("d.pending && d.may_apply(now)") && body.contains("self.apply_geometry(d.win, false)"));
    }

    #[test]
    fn flush_pending_drag_flushes_the_held_back_geometry_at_once() {
        // The paced move fires from the poll timeout after drain_events has already flushed, so
        // without its own flush the ConfigureWindow waits in the write buffer for the next event.
        let src = include_str!("wm.rs");
        for f in ["pub fn flush_pending_drag(&mut self) {", "pub fn commit_pending_drag(&mut self) {"] {
            let body = src.split(f).nth(1).unwrap();
            let body = &body[..body.find("\n    }\n").unwrap()];
            let apply = body.find("self.apply_geometry(d.win, false)").expect(f);
            let flush = body.find("self.x.conn.flush()").unwrap_or_else(|| panic!("{f} never flushes"));
            assert!(apply < flush, "{f} flushes after applying the geometry");
        }
    }

    #[test]
    fn end_drag_always_commits_a_held_back_move_or_resize() {
        // end_drag sends `float` whenever a geometry is pending, whatever the pace says.
        let src = include_str!("wm.rs");
        let body = src.split("pub fn end_drag(&mut self) {").nth(1).unwrap();
        let body = &body[..body.find("\n    }\n").unwrap()];
        let flush = body.find("d.pending").expect("end_drag checks the pending geometry");
        let apply = body.find("self.apply_geometry(d.win, false)").expect("end_drag applies it");
        let take = body.find("self.drag.take()").unwrap();
        assert!(flush < apply && apply < take, "the geometry goes out before the drag ends");
        // The release itself goes through drag_motion (paced) and then end_drag (unpaced).
        let events = include_str!("events.rs");
        let release = events.split("fn on_release(").nth(1).unwrap();
        let release = &release[..release.find("return;").unwrap()];
        assert!(release.find("self.drag_motion(").unwrap() < release.find("self.finish_drag(").unwrap());
        let t0 = Instant::now();
        for op in [DragOp::Move, DragOp::Resize(ResizeEdges::new(true, false, true, false))] {
            let mut d = Drag::new(1, op, (0, 0), Rect::default());
            d.note_geometry(t0, true);
            d.note_geometry(t0 + Duration::from_millis(2), false);
            assert!(d.pending && !d.may_apply(t0 + Duration::from_millis(2)), "{op:?} held back by the pace");
        }
    }

    #[test]
    fn a_dragged_move_skips_the_per_tick_round_trips() {
        let src = include_str!("wm.rs");
        let body = src.split("pub fn apply_geometry(&mut self, win: Window, force: bool) {").nth(1).unwrap();
        let body = &body[..body.find("\n    }\n").unwrap()];
        // No redirect re-check (query_tree + 2 replies per child) on each move tick.
        assert!(body.contains("(resized || !user_moving(self.drag.as_ref(), win))"));
        assert!(body.contains("c.redirect.as_mut().filter(|_| resized)"));
        for sync in [".reply()", "query_pointer", "get_geometry", "get_property", "current_theme"] {
            assert!(!body.contains(sync), "{sync} in apply_geometry");
        }
        let motion = src.split("pub fn drag_motion(&mut self, x: i32, y: i32, mods: u16) {").nth(1).unwrap();
        let motion = &motion[..motion.find("\n    }\n").unwrap()];
        for slow in ["collect()", ".reply()", "current_theme", "Vec::new"] {
            assert!(!motion.contains(slow), "{slow} in drag_motion");
        }
    }

    fn dialog_for(win: Window, parent: Window) -> Client {
        let mut d = mock_client(win, WinType::Dialog, Some(0), State::default());
        d.transient_for = Some(parent);
        d
    }

    fn stack_of(clients: &HashMap<Window, Client>, raised: &[Window], monitors: &[Rect]) -> Vec<Window> {
        let items: Vec<crate::stack::Item> = raised
            .iter()
            .map(|w| &clients[w])
            .map(|c| crate::stack::Item {
                win: c.win,
                layer: c.layer(is_borderless_fullscreen_on(c, monitors), true),
                parent: c.transient_for,
            })
            .collect();
        crate::stack::order(&items)
    }

    #[test]
    fn file_dialog_stacks_directly_above_its_maximized_active_browser() {
        let monitors = [Rect::new(0, 0, 3840, 2160)];
        let mut browser = mock_client(1, WinType::Normal, Some(0), State::default());
        (browser.state.max_h, browser.state.max_v) = (true, true);
        let other = mock_client(2, WinType::Normal, Some(0), State::default());
        let clients = HashMap::from([(1, browser), (2, other), (3, dialog_for(3, 1))]);
        // Dialog mapped first, then the browser raised by a click: the dialog still rides on top.
        assert_eq!(stack_of(&clients, &[3, 2, 1], &monitors), [2, 1, 3]);
        assert_eq!(stack_of(&clients, &[1, 3, 2], &monitors), [1, 3, 2]);
        assert_eq!(transient_ancestors(&clients, 3), [1]);
        assert!(hidden_ancestors(&clients, 3).is_empty());
    }

    #[test]
    fn dialog_over_fullscreen_parent_is_lifted_with_it() {
        let monitors = [Rect::new(0, 0, 3840, 2160)];
        let mut game = mock_client(1, WinType::Normal, Some(0), State::default());
        game.state.fullscreen = true;
        let dock = mock_client(2, WinType::Dock, None, State::default());
        let clients = HashMap::from([(1, game), (2, dock), (3, dialog_for(3, 1))]);
        assert_eq!(stack_of(&clients, &[3, 1, 2], &monitors), [2, 1, 3]);
    }

    #[test]
    fn dialog_with_missing_or_unmanaged_parent_maps_on_top_of_the_current_desktop() {
        let monitors = [Rect::new(0, 0, 3840, 2160)];
        let browser = mock_client(1, WinType::Normal, Some(0), State::default());
        // WM_TRANSIENT_FOR names a window the WM does not know (gone, unmapped leader, other screen).
        let orphan = dialog_for(9, 0x0bad_f00d);
        let clients = HashMap::from([(1, browser), (9, orphan)]);
        assert!(transient_ancestors(&clients, 9).is_empty());
        assert!(hidden_ancestors(&clients, 9).is_empty());
        // Raised last by manage(): top of the normal layer, not lost below the browser.
        assert_eq!(stack_of(&clients, &[1, 9], &monitors), [1, 9]);
        assert!(clients[&9].on_desktop(0));
        // Cycles are cut, never followed forever.
        let mut a = dialog_for(20, 21);
        a.state.hidden = true;
        let cyc = HashMap::from([(20, a), (21, dialog_for(21, 20))]);
        assert_eq!(transient_ancestors(&cyc, 21), [20]);
        assert_eq!(hidden_ancestors(&cyc, 21), [20]);
    }

    #[test]
    fn dialog_of_a_minimized_window_brings_its_parent_chain_back() {
        let mut browser = mock_client(1, WinType::Normal, Some(0), State::default());
        browser.state.hidden = true;
        let mut settings = dialog_for(2, 1);
        settings.state.hidden = true;
        let clients = HashMap::from([(1, browser), (2, settings), (3, dialog_for(3, 2))]);
        assert_eq!(transient_ancestors(&clients, 3), [2, 1]);
        assert_eq!(hidden_ancestors(&clients, 3), [2, 1]);
    }

    #[test]
    fn only_a_shown_never_drawn_window_moving_on_screen_is_blanked() {
        let mut c = mock_client(1, WinType::Normal, Some(0), State::default());
        (c.shown, c.client_mapped, c.unpainted) = (true, true, 7);
        let (titled, bare) = ((2, 62), (0, 0));
        assert!(stale_pixels_would_move(&c, titled, bare), "losing the title bar moves it up 62 px");
        assert!(!stale_pixels_would_move(&c, bare, bare), "a resize in place copies nothing wrong");
        let drawn = Client { unpainted: x11rb::NONE, ..mock_client(1, WinType::Normal, Some(0), State::default()) };
        assert!(!stale_pixels_would_move(&Client { shown: true, client_mapped: true, ..drawn }, titled, bare));
        c.shown = false;
        assert!(!stale_pixels_would_move(&c, titled, bare), "nothing on screen while the frame is unmapped");
    }

    #[test]
    fn resize_sync_wait_gates_bursts_until_ack_or_40ms_timeout_fallback() {
        let ms = Duration::from_millis;
        let t0 = Instant::now();
        let edges = ResizeEdges::new(false, true, false, true);
        let mut d = Drag::new(7, DragOp::Resize(edges), (0, 0), Rect::default());

        // Step 1 applies immediately and arms an extended SyncWait.
        assert!(d.may_apply(t0));
        d.sync_wait = Some(SyncWait { win: 7, target: 240, extended: true, sent_at: t0 });
        d.note_geometry(t0, true);

        // At 16 ms (> RESIZE_PACE_MS = 12 ms), configure must STILL wait while SyncWait is unacked!
        let t16 = t0 + ms(16);
        assert!(!d.may_apply(t16), "held back for pending _NET_WM_SYNC_REQUEST ack");
        d.note_geometry(t16, false);
        assert!(d.pending);
        assert_eq!(d.wait_ms(t16), Some(24), "main loop sleeps until the 40 ms sync timeout, not 12 ms");

        // Odd/in-flight or wrong-window counter notifications never prematurely release the gate.
        let sw = d.sync_wait.unwrap();
        assert!(!sw.satisfied_by(99, 240));
        assert!(!sw.satisfied_by(7, 239));
        assert!(!sw.satisfied_by(7, 241), "odd extended counter means still painting");
        assert!(sw.satisfied_by(7, 240), "even target completes extended frame");

        // Case A: client ack arrives at 18 ms -> immediately unblocked since >= 12 ms pace.
        let t18 = t0 + ms(18);
        d.sync_wait = None;
        assert!(d.may_apply(t18));
        d.note_geometry(t18, true);
        assert!(!d.pending);

        // Case B: fast client ack at 4 ms -> sync clears, pace still holds until 12 ms.
        let t20 = t0 + ms(20);
        d.sync_wait = Some(SyncWait { win: 7, target: 480, extended: true, sent_at: t20 });
        d.note_geometry(t20, true);
        d.sync_wait = None;
        assert!(!d.may_apply(t20 + ms(4)), "pace still caps fast client above 83 Hz");
        d.note_geometry(t20 + ms(4), false);
        assert_eq!(d.wait_ms(t20 + ms(4)), Some(8));
        assert!(d.may_apply(t20 + ms(RESIZE_PACE_MS)));
        d.note_geometry(t20 + ms(RESIZE_PACE_MS), true);

        // Case C: stalled client never acks -> 40 ms timeout fallback guarantees resize never hangs.
        let t40_start = t0 + ms(40);
        d.sync_wait = Some(SyncWait { win: 7, target: 720, extended: true, sent_at: t40_start });
        d.note_geometry(t40_start, true);
        assert!(!d.may_apply(t40_start + ms(39)));
        d.note_geometry(t40_start + ms(39), false);
        assert_eq!(d.wait_ms(t40_start + ms(39)), Some(1));
        assert_eq!(RESIZE_SYNC_TIMEOUT_MS, 40);
        assert!(d.may_apply(t40_start + ms(RESIZE_SYNC_TIMEOUT_MS)), "timeout releases stalled resize");
    }

    #[test]
    fn frame_creation_uses_north_west_gravity_and_none_background() {
        let src = include_str!("wm.rs");
        let body = src.split("fn frame_client(").nth(1).unwrap();
        let body = &body[..body.find("\n    }\n").unwrap()];
        assert!(body.contains(".background_pixmap(BackPixmap::NONE)"), "frame never clears to black");
        assert!(body.contains(".bit_gravity(Gravity::NORTH_WEST)"), "frame keeps pixels pinned on resize");

        let apply_body = src.split("pub fn apply_geometry(&mut self, win: Window, force: bool) {").nth(1).unwrap();
        let apply_body = &apply_body[..apply_body.find("\n    }\n").unwrap()];
        assert!(apply_body.contains("!user_resizing"), "no per-tick child query_tree round trips during resize");
    }

    #[test]
    fn resize_pace_tracks_160_hz_refresh_and_borderless_fullscreen_has_no_grip() {
        let edges = ResizeEdges::new(false, true, false, true);
        let t0 = Instant::now();
        let mut d = Drag::new(1, DragOp::Resize(edges), (0, 0), Rect::default());
        d.resize_pace = Duration::from_micros(6_250);
        assert_eq!(d.pace(), Duration::from_micros(6_250));
        d.note_geometry(t0, true);
        assert!(!d.may_apply(t0 + Duration::from_micros(6_000)));
        d.note_geometry(t0 + Duration::from_micros(6_000), false);
        assert_eq!(d.wait(t0 + Duration::from_micros(6_000)), Some(Duration::from_micros(250)));
        assert!(d.may_apply(t0 + Duration::from_micros(6_250)));

        let monitors = [Rect::new(0, 0, 3840, 2160), Rect::new(3840, 0, 1920, 1080)];
        let borderless = windowed_borderless_game(10, monitors[0]);
        assert!(wants_grip(&borderless));
        assert!(!wants_grip_on(&borderless, &monitors), "borderless-fullscreen must never bleed grip onto neighbor monitor");
        let smaller = windowed_borderless_game(11, Rect::new(100, 100, 1600, 900));
        assert!(wants_grip_on(&smaller, &monitors));

        assert_eq!(effective_physics_mode(PhysicsMode::Elastic, true), PhysicsMode::Off);
        assert_eq!(effective_physics_mode(PhysicsMode::Springs, true), PhysicsMode::Off);
        assert_eq!(effective_physics_mode(PhysicsMode::Elastic, false), PhysicsMode::Elastic);

        let area = Rect::new(0, 0, 1920, 1080);
        assert_eq!(motion_bounds_for(PhysicsMode::Springs, false, Rect::new(100, 100, 800, 600), area), None);
        assert_eq!(motion_bounds_for(PhysicsMode::Springs, true, Rect::new(100, 100, 800, 600), area), Some(area));
        assert_eq!(motion_bounds_for(PhysicsMode::Elastic, false, Rect::new(100, 100, 800, 600), area), Some(area));
        assert_eq!(motion_bounds_for(PhysicsMode::Elastic, false, Rect::new(2200, 100, 800, 600), area), None);
        assert_eq!(motion_bounds_for(PhysicsMode::Elastic, true, Rect::new(2200, 100, 800, 600), area), None);

        assert!(should_block_activate(2, true, false, false), "never switch focus mid-drag");
        assert!(should_block_activate(1, false, true, false), "background app blocked over fullscreen");
        assert!(!should_block_activate(2, false, true, false), "pager/switcher allowed over fullscreen");
        assert!(!should_block_activate(1, false, true, true), "descendant/fullscreen self allowed");
        assert!(!should_block_activate(1, false, false, false), "normal focus allowed when idle");
    }
}
