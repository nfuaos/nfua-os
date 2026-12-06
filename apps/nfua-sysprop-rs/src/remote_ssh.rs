//! Remote tab, "Remote Desktop & SSH" box: the SSH server button, the SSH port (22/tcp) firewall
//! button and their layout next to "Services...".
//!
//! Everything here is pure (state -> label / argv / rects) except [`toggle_ssh`], which only
//! mutates through the [`SshOps`] trait and refuses whenever the read-only gate is set
//! (automation session, test harness, `$NFUA_SYSPROP_READONLY`).

use serde::{Deserialize, Serialize};
use serde_json::Value;

use crate::sysinfo::ClassicRemoteState;
use crate::widgets::{spx, Rect};

/// Distribution package that provides the SSH server.
pub const SSH_PACKAGE: &str = "openssh-server";
/// Main SSH server unit (`ssh.service` on Debian / Ubuntu).
pub const SSH_SERVICE: &str = "ssh.service";
/// Socket-activation unit; stopping SSH stops it too so a new connection cannot respawn the server.
pub const SSH_SOCKET: &str = "ssh.socket";
/// Port spec handed to the firewall's "Add an app" dialog.
pub const SSH_FIREWALL_PORT: &str = "tcp/22";
/// Rule name shown in the firewall's Allowed apps list.
pub const SSH_FIREWALL_NAME: &str = "SSH Server";

// ---------------------------------------------------------------------------
// Button 1: SSH server
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum SshAction {
    /// Package missing: open the App Installer on the package (non-blocking, its own polkit).
    Install,
    /// Installed but neither the service nor its socket is active: enable + start.
    Start,
    /// Service running or socket listening: stop + disable.
    Stop,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct SshButton {
    pub action: SshAction,
    pub label: &'static str,
    pub enabled: bool,
}

pub fn ssh_button(ssh: &ClassicRemoteState, installer: bool, gate: Option<&str>) -> SshButton {
    if !ssh.installed {
        return SshButton {
            action: SshAction::Install,
            label: "Install OpenSSH...",
            enabled: installer,
        };
    }
    let (action, label) = if matches!(ssh.state.as_str(), "running" | "listening") {
        (SshAction::Stop, "Stop SSH")
    } else {
        (SshAction::Start, "Start SSH")
    };
    SshButton {
        action,
        label,
        enabled: gate.is_none(),
    }
}

/// Arguments for `nfua-install`: Browse page with the SSH server package selected.
pub fn install_argv() -> Vec<String> {
    vec!["--page".into(), "browse".into(), "--package".into(), SSH_PACKAGE.into()]
}

/// The systemd calls the toggle needs (system bus, polkit asks for the password).
pub trait SshOps {
    fn enable(&self, unit: &str) -> Result<(), String>;
    fn disable(&self, unit: &str) -> Result<(), String>;
    fn start(&self, unit: &str) -> Result<(), String>;
    fn stop(&self, unit: &str) -> Result<(), String>;
}

/// Start (enable + start ssh.service) or stop (stop + disable ssh.service, and stop + disable
/// ssh.socket when present). Refuses with the gate text when a read-only gate is set, and
/// refuses starting SSH unless `confirmed_start` is true.
pub fn toggle_ssh(
    ssh: &ClassicRemoteState,
    gate: Option<&str>,
    confirmed_start: bool,
    ops: &dyn SshOps,
) -> Result<SshAction, String> {
    if let Some(g) = gate {
        return Err(g.to_string());
    }
    if !ssh.installed {
        return Err("The SSH server is not installed.".into());
    }
    match ssh_button(ssh, false, None).action {
        SshAction::Stop => {
            if ssh.socket.is_some() {
                ops.stop(SSH_SOCKET)?;
            }
            ops.stop(SSH_SERVICE)?;
            if ssh.socket.is_some() {
                ops.disable(SSH_SOCKET)?;
            }
            ops.disable(SSH_SERVICE)?;
            Ok(SshAction::Stop)
        }
        _ => {
            if !confirmed_start {
                return Err("Enabling the SSH server requires confirmation.".into());
            }
            ops.enable(SSH_SERVICE)?;
            ops.start(SSH_SERVICE)?;
            Ok(SshAction::Start)
        }
    }
}

// ---------------------------------------------------------------------------
// Button 2: SSH port 22/tcp in the firewall
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Copy, PartialEq, Eq, Default, Serialize, Deserialize)]
#[serde(rename_all = "snake_case")]
pub enum FirewallMode {
    /// No firewall tool, harness, or the listing failed.
    #[default]
    Unknown,
    Off,
    On,
}

#[derive(Debug, Clone, Copy, PartialEq, Eq, Default, Serialize, Deserialize)]
pub struct SshPortState {
    pub firewall: FirewallMode,
    /// An enabled inbound allow rule covers 22/tcp.
    pub allowed: bool,
}

/// Does a ufw-style port list ("22", "22,80", "20:30", "1000-2000", "22/tcp|53/udp") cover `port`?
fn ports_cover(list: &str, port: u16) -> bool {
    list.split([',', ' ']).filter(|s| !s.is_empty()).any(|tok| {
        let tok = tok.trim();
        if tok.eq_ignore_ascii_case("any") {
            return true;
        }
        if let Some((a, b)) = tok.split_once([':', '-']) {
            match (a.trim().parse::<u16>(), b.trim().parse::<u16>()) {
                (Ok(a), Ok(b)) => a <= port && port <= b,
                _ => false,
            }
        } else {
            tok.parse::<u16>().ok() == Some(port)
        }
    })
}

fn proto_has_tcp(proto: &str) -> bool {
    let p = proto.to_ascii_lowercase();
    p.is_empty() || p.contains("tcp") || p == "any"
}

/// Read the SSH port from `nfua-firewall --list --json` (read-only listing).
pub fn ssh_port_from_listing(v: &Value) -> SshPortState {
    if v.get("read_error").is_some_and(|e| !e.is_null()) || v.get("enabled").is_none() {
        return SshPortState::default();
    }
    let on = v.get("enabled").and_then(Value::as_bool).unwrap_or(false);
    let s = |r: &Value, k: &str| r.get(k).and_then(Value::as_str).unwrap_or("").to_string();

    let rule_ok = v.get("inbound").and_then(Value::as_array).is_some_and(|rows| {
        rows.iter().any(|r| {
            let action = s(r, "action").to_ascii_lowercase();
            let enabled = s(r, "enabled");
            let lport = s(r, "local_port");
            matches!(action.as_str(), "allow" | "limit")
                && (enabled.is_empty() || enabled.eq_ignore_ascii_case("yes"))
                && ports_cover(&lport, 22)
                && proto_has_tcp(&s(r, "protocol"))
        })
    });
    let app_ok = v.get("allowed_apps").and_then(Value::as_array).is_some_and(|apps| {
        apps.iter().any(|a| {
            let ticked = a.get("private").and_then(Value::as_bool).unwrap_or(false)
                || a.get("public").and_then(Value::as_bool).unwrap_or(false);
            ticked
                && s(a, "ports").split('|').any(|part| {
                    let (ports, proto) = part.split_once('/').unwrap_or((part, ""));
                    proto_has_tcp(proto) && ports_cover(ports, 22)
                })
        })
    });
    SshPortState {
        firewall: if on { FirewallMode::On } else { FirewallMode::Off },
        allowed: rule_ok || app_ok,
    }
}

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub enum PortAction {
    /// Firewall on, 22/tcp blocked: Allowed apps with "Add an app" pre-filled (Add + polkit there).
    AllowPort,
    /// Firewall on, 22/tcp allowed: Allowed apps page, where the user unticks / removes the rule.
    ManageRules,
    /// Firewall off or unknown: the firewall's status page.
    OpenFirewall,
}

#[derive(Debug, Clone, PartialEq, Eq)]
pub struct PortButton {
    pub action: PortAction,
    pub label: &'static str,
    pub enabled: bool,
}

pub fn port_button(p: &SshPortState, firewall_tool: bool) -> PortButton {
    let (action, label) = match (p.firewall, p.allowed) {
        (FirewallMode::On, false) => (PortAction::AllowPort, "Open SSH Port (22)"),
        (FirewallMode::On, true) => (PortAction::ManageRules, "Close SSH Port (22)"),
        _ => (PortAction::OpenFirewall, "Open Ports..."),
    };
    PortButton {
        action,
        label,
        enabled: firewall_tool,
    }
}

/// Arguments for `nfua-firewall`; the firewall itself confirms, asks polkit and keeps its own
/// read-only gate, so nothing changes from here.
pub fn firewall_argv(action: PortAction) -> Vec<String> {
    match action {
        PortAction::AllowPort => vec![
            "--page".into(),
            "apps".into(),
            "--allow-port".into(),
            SSH_FIREWALL_PORT.into(),
            "--name".into(),
            SSH_FIREWALL_NAME.into(),
        ],
        PortAction::ManageRules => vec!["--page".into(), "apps".into()],
        PortAction::OpenFirewall => Vec::new(),
    }
}

pub fn port_status_text(p: &SshPortState) -> &'static str {
    match (p.firewall, p.allowed) {
        (FirewallMode::On, true) => "Port 22/tcp: Allowed (firewall on)",
        (FirewallMode::On, false) => "Port 22/tcp: Blocked (firewall on)",
        (FirewallMode::Off, _) => "Port 22/tcp: Not filtered (firewall off)",
        (FirewallMode::Unknown, _) => "Port 22/tcp: Firewall status unknown",
    }
}

// ---------------------------------------------------------------------------
// Layout
// ---------------------------------------------------------------------------

#[derive(Debug, Clone, Copy, PartialEq, Eq)]
pub struct SshBoxLayout {
    pub group: Rect,
    /// Top-left of the status text and its wrap width.
    pub text_x: i32,
    pub text_y: i32,
    pub text_w: i32,
    pub btn_ssh: Rect,
    pub btn_port: Rect,
    pub btn_services: Rect,
}

/// Logical height of the box: title, three status lines, one button row.
pub const SSH_BOX_H: i32 = 112;

/// `x` / `cy` / `pw` = the group box's outer rect (as in the Remote tab), `bh` = button height.
pub fn ssh_box_layout(x: i32, cy: i32, pw: i32, bh: i32, scale: f32) -> SshBoxLayout {
    let g_h = spx(SSH_BOX_H, scale);
    let gx = x + spx(10, scale);
    let giw = pw - spx(20, scale);
    let by = cy + g_h - spx(12, scale) - bh;
    let gap = spx(6, scale);
    let ssh_w = spx(124, scale);
    let port_w = spx(136, scale);
    let svc_w = spx(86, scale);
    SshBoxLayout {
        group: Rect::new(x, cy, pw, g_h),
        text_x: gx,
        text_y: cy + spx(22, scale),
        text_w: giw,
        btn_ssh: Rect::new(gx, by, ssh_w, bh),
        btn_port: Rect::new(gx + ssh_w + gap, by, port_w, bh),
        btn_services: Rect::new(gx + giw - svc_w, by, svc_w, bh),
    }
}

#[cfg(test)]
mod tests {
    use super::*;
    use serde_json::json;
    use std::cell::RefCell;

    fn st(installed: bool, state: &str, socket: bool) -> ClassicRemoteState {
        ClassicRemoteState {
            installed,
            state: state.into(),
            unit: SSH_SERVICE.into(),
            socket: socket.then(|| SSH_SOCKET.to_string()),
        }
    }

    #[derive(Default)]
    struct Rec(RefCell<Vec<String>>);
    impl SshOps for Rec {
        fn enable(&self, u: &str) -> Result<(), String> {
            self.0.borrow_mut().push(format!("enable {u}"));
            Ok(())
        }
        fn disable(&self, u: &str) -> Result<(), String> {
            self.0.borrow_mut().push(format!("disable {u}"));
            Ok(())
        }
        fn start(&self, u: &str) -> Result<(), String> {
            self.0.borrow_mut().push(format!("start {u}"));
            Ok(())
        }
        fn stop(&self, u: &str) -> Result<(), String> {
            self.0.borrow_mut().push(format!("stop {u}"));
            Ok(())
        }
    }

    #[test]
    fn ssh_button_not_installed() {
        let b = ssh_button(&st(false, "not_installed", false), true, None);
        assert_eq!((b.action, b.label, b.enabled), (SshAction::Install, "Install OpenSSH...", true));
        // Installer flow is not gated here (the App Installer keeps its own gate) but needs the tool.
        assert!(ssh_button(&st(false, "not_installed", false), true, Some("gate")).enabled);
        assert!(!ssh_button(&st(false, "not_installed", false), false, None).enabled);
        assert_eq!(install_argv(), ["--page", "browse", "--package", "openssh-server"]);
    }

    #[test]
    fn ssh_button_installed_stopped_and_running() {
        let b = ssh_button(&st(true, "stopped", false), false, None);
        assert_eq!((b.action, b.label, b.enabled), (SshAction::Start, "Start SSH", true));
        let b = ssh_button(&st(true, "running", false), false, None);
        assert_eq!((b.action, b.label), (SshAction::Stop, "Stop SSH"));
        let b = ssh_button(&st(true, "listening", true), false, None);
        assert_eq!((b.action, b.label), (SshAction::Stop, "Stop SSH"));
        // Automation / test gate greys out start / stop.
        assert!(!ssh_button(&st(true, "stopped", false), true, Some("gate")).enabled);
        assert!(!ssh_button(&st(true, "running", false), true, Some("gate")).enabled);
    }

    #[test]
    fn toggle_refuses_under_gate_without_any_call() {
        let rec = Rec::default();
        for s in [st(true, "stopped", false), st(true, "running", true), st(false, "not_installed", false)] {
            let err = toggle_ssh(&s, Some("Started from an automation session"), true, &rec).unwrap_err();
            assert!(err.contains("automation"));
        }
        assert!(rec.0.borrow().is_empty());
    }

    #[test]
    fn toggle_start_requires_confirmation() {
        let rec = Rec::default();
        let err = toggle_ssh(&st(true, "stopped", false), None, false, &rec).unwrap_err();
        assert!(err.contains("confirmation"));
        assert!(rec.0.borrow().is_empty());
    }

    #[test]
    fn toggle_start_and_stop_sequences() {
        let rec = Rec::default();
        assert_eq!(toggle_ssh(&st(true, "stopped", false), None, true, &rec), Ok(SshAction::Start));
        assert_eq!(*rec.0.borrow(), ["enable ssh.service", "start ssh.service"]);

        let rec = Rec::default();
        assert_eq!(toggle_ssh(&st(true, "running", false), None, false, &rec), Ok(SshAction::Stop));
        assert_eq!(*rec.0.borrow(), ["stop ssh.service", "disable ssh.service"]);

        let rec = Rec::default();
        assert_eq!(toggle_ssh(&st(true, "listening", true), None, false, &rec), Ok(SshAction::Stop));
        assert_eq!(
            *rec.0.borrow(),
            ["stop ssh.socket", "stop ssh.service", "disable ssh.socket", "disable ssh.service"]
        );

        let rec = Rec::default();
        assert!(toggle_ssh(&st(false, "not_installed", false), None, true, &rec).is_err());
        assert!(rec.0.borrow().is_empty());
    }

    #[test]
    fn toggle_stop_propagates_socket_disable_error() {
        struct FailDisableSocket(Rec);
        impl SshOps for FailDisableSocket {
            fn enable(&self, u: &str) -> Result<(), String> {
                self.0.enable(u)
            }
            fn disable(&self, u: &str) -> Result<(), String> {
                if u == SSH_SOCKET {
                    Err("socket disable failed".into())
                } else {
                    self.0.disable(u)
                }
            }
            fn start(&self, u: &str) -> Result<(), String> {
                self.0.start(u)
            }
            fn stop(&self, u: &str) -> Result<(), String> {
                self.0.stop(u)
            }
        }
        let ops = FailDisableSocket(Rec::default());
        let err = toggle_ssh(&st(true, "listening", true), None, false, &ops).unwrap_err();
        assert!(err.contains("socket disable failed"));
        assert_eq!(*ops.0.0.borrow(), ["stop ssh.socket", "stop ssh.service"]);
    }

    fn listing(enabled: bool, inbound: Value, apps: Value) -> Value {
        json!({"enabled": enabled, "status": if enabled {"active"} else {"inactive"},
               "read_error": null, "inbound": inbound, "allowed_apps": apps})
    }

    #[test]
    fn port_state_from_firewall_listing() {
        // Firewall off.
        let p = ssh_port_from_listing(&listing(false, json!([]), json!([])));
        assert_eq!(p, SshPortState { firewall: FirewallMode::Off, allowed: false });
        // On, nothing for 22.
        let other = json!([{"action":"Allow","enabled":"Yes","local_port":"52145","protocol":"TCP + UDP"}]);
        let p = ssh_port_from_listing(&listing(true, other, json!([])));
        assert_eq!(p, SshPortState { firewall: FirewallMode::On, allowed: false });
        // On, explicit 22/tcp rule.
        let r22 = json!([{"action":"Allow","enabled":"Yes","local_port":"22","protocol":"TCP"}]);
        assert!(ssh_port_from_listing(&listing(true, r22, json!([]))).allowed);
        // On, "any" inbound rule covering TCP allows 22/tcp; UDP-only "any" does not.
        let any_tcp = json!([{"action":"Allow","enabled":"Yes","local_port":"any","protocol":"TCP"}]);
        assert!(ssh_port_from_listing(&listing(true, any_tcp, json!([]))).allowed);
        let any_udp = json!([{"action":"Allow","enabled":"Yes","local_port":"any","protocol":"UDP"}]);
        assert!(!ssh_port_from_listing(&listing(true, any_udp, json!([]))).allowed);
        // Range covering 22, but UDP only -> not allowed.
        let udp = json!([{"action":"Allow","enabled":"Yes","local_port":"20:30","protocol":"UDP"}]);
        assert!(!ssh_port_from_listing(&listing(true, udp, json!([]))).allowed);
        // Disabled rule -> not allowed; block rule -> not allowed.
        let dis = json!([{"action":"Allow","enabled":"No","local_port":"22","protocol":"TCP"},
                         {"action":"Block","enabled":"Yes","local_port":"22","protocol":"TCP"}]);
        assert!(!ssh_port_from_listing(&listing(true, dis, json!([]))).allowed);
        // Ticked application profile with 22/tcp.
        let apps = json!([{"ports":"22/tcp","private":true,"public":false}]);
        assert!(ssh_port_from_listing(&listing(true, json!([]), apps)).allowed);
        let apps = json!([{"ports":"22/tcp","private":false,"public":false}]);
        assert!(!ssh_port_from_listing(&listing(true, json!([]), apps)).allowed);
        // Read error / garbage -> unknown.
        let bad = json!({"enabled": true, "read_error": "permission denied"});
        assert_eq!(ssh_port_from_listing(&bad).firewall, FirewallMode::Unknown);
        assert_eq!(ssh_port_from_listing(&json!({})).firewall, FirewallMode::Unknown);
    }

    #[test]
    fn ports_cover_formats() {
        assert!(ports_cover("22", 22));
        assert!(ports_cover("80,22,443", 22));
        assert!(ports_cover("20:30", 22));
        assert!(ports_cover("1-100", 22));
        assert!(!ports_cover("2222", 22));
        assert!(!ports_cover("23:30", 22));
        assert!(!ports_cover("", 22));
    }

    #[test]
    fn port_button_states_and_argv() {
        let on_closed = SshPortState { firewall: FirewallMode::On, allowed: false };
        let on_open = SshPortState { firewall: FirewallMode::On, allowed: true };
        let off = SshPortState { firewall: FirewallMode::Off, allowed: false };
        let unk = SshPortState::default();

        let b = port_button(&on_closed, true);
        assert_eq!((b.action, b.label, b.enabled), (PortAction::AllowPort, "Open SSH Port (22)", true));
        assert_eq!(firewall_argv(b.action), ["--page", "apps", "--allow-port", "tcp/22", "--name", "SSH Server"]);
        let b = port_button(&on_open, true);
        assert_eq!((b.action, b.label), (PortAction::ManageRules, "Close SSH Port (22)"));
        assert_eq!(firewall_argv(b.action), ["--page", "apps"]);
        for p in [off, unk] {
            let b = port_button(&p, true);
            assert_eq!((b.action, b.label), (PortAction::OpenFirewall, "Open Ports..."));
            assert!(firewall_argv(b.action).is_empty());
        }
        assert!(!port_button(&on_closed, false).enabled);

        assert_eq!(port_status_text(&on_open), "Port 22/tcp: Allowed (firewall on)");
        assert_eq!(port_status_text(&on_closed), "Port 22/tcp: Blocked (firewall on)");
        assert_eq!(port_status_text(&off), "Port 22/tcp: Not filtered (firewall off)");
        assert_eq!(port_status_text(&unk), "Port 22/tcp: Firewall status unknown");
    }

    fn overlaps(a: Rect, b: Rect) -> bool {
        a.x < b.x + b.w && b.x < a.x + a.w && a.y < b.y + b.h && b.y < a.y + a.h
    }
    fn inside(inner: Rect, outer: Rect) -> bool {
        inner.x >= outer.x && inner.y >= outer.y && inner.x + inner.w <= outer.x + outer.w && inner.y + inner.h <= outer.y + outer.h
    }

    #[test]
    fn layout_non_overlapping_at_100_and_200() {
        for scale in [1.0_f32, 1.25, 1.5, 2.0] {
            // Same numbers as the Remote tab: window 420 x 486, pane margin 10, the two boxes above
            // (installed host = 146, client = 88) plus 8 px gaps.
            let pane = Rect::new(spx(8, scale), spx(30, scale), spx(404, scale), spx(417, scale));
            let m = spx(10, scale);
            let x = pane.x + m;
            let pw = pane.w - m * 2;
            let cy = pane.y + m + spx(146, scale) + spx(8, scale) + spx(88, scale) + spx(8, scale);
            let bh = spx(24, scale);
            let l = ssh_box_layout(x, cy, pw, bh, scale);

            let btns = [l.btn_ssh, l.btn_port, l.btn_services];
            for (i, a) in btns.iter().enumerate() {
                assert!(inside(*a, l.group), "button {i} clips at {scale}");
                for b in &btns[i + 1..] {
                    assert!(!overlaps(*a, *b), "buttons overlap at {scale}");
                }
            }
            assert!(l.btn_port.x + l.btn_port.w + spx(6, scale) <= l.btn_services.x);
            // Three status lines (~15 px each) fit above the button row.
            assert!(l.text_y + spx(3 * 15, scale) <= l.btn_ssh.y);
            // Box stays inside the tab page with the bottom margin.
            assert!(l.group.y + l.group.h <= pane.y + pane.h - m, "box leaves the page at {scale}");
            assert_eq!(l.btn_ssh.h, bh);
        }
    }
}
