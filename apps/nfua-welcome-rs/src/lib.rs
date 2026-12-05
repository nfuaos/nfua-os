//! `nfua-welcome-rs` — Native Rust 1:1 drop-in rewrite of NFUA OS Welcome (First Sign-In Setup).

mod draw;
mod extras;
mod finish;
mod gpu;
mod keyboard;
mod marker;
mod network;
mod os_update;
mod restore;
mod safety;
mod starter;
mod studio;
mod system_setup;
mod ui;

use finish::Choice;
use keyboard::KeyboardChoice;
use nfua_common_rs::cli::{self, KeyTable};
use nfua_common_rs::ipc;
use nfua_common_rs::paths;
use safety::{APP, CFG_APP, VERSION};
use serde_json::{json, Value};
use starter::BrowserChoice;
use std::env;
use std::io;
use std::path::PathBuf;
use std::process::ExitCode;
use std::time::Duration;
use studio::LookChoice;
use system_setup::{DisplayChoice, PowerChoice, SystemChoice};
use ui::UiOptions;

const HELP_TEXT: &str = "\
Welcome (NFUA OS): the first sign-in setup (keyboard, display & power, look, apps, OS update).

    nfua-welcome                       open Welcome (also when it was done before)
    nfua-welcome --standalone          open Welcome in a standalone resizable window
    nfua-welcome --first-sign-in       what the autostart entry runs: exits at once when this user
                                       was welcomed already (the marker) or in the live USB session
                                       (boot=casper), else opens Welcome
    nfua-welcome --reset               forget that this user was welcomed (shows at the next sign-in)
    nfua-welcome --plan [CHOICE]       what Finish would do (JSON, nothing changed); CHOICE:
        --layouts us,ua [--variants ,] [--switch keep|none|grp:...] [--system-keyboard]
        --refresh-rate HZ  --display-scale 100|125|150|175|200
        --power always-on|balanced|custom [--screen-off 0|5|10|15|30|60]
                [--sleep 0|15|30|60|120] [--lock never|sleep|screen-off]
        --scroll-lines 3|5|8  --cursor-size 24|32|48  --numlock on|off  --audio-sink NAME
        --mode light|dark  --accent '#rrggbb'  --accent-surfaces yes|no
        --ui-style classic|modern  --style classic|modern
        --folder-icons classic|esports  --corner-radius 0|4|8|12
        --live-wallpaper off|aurora-silk|starfield|polyhedra
        --extras ID[,ID...]  --apps ID[,ID...]  --browser ID [--default-browser] [--pin-browser]
        --os-update [PKG,...]   upgrade the NFUA OS packages (administrator password)
    nfua-welcome --finish [CHOICE] --yes   do it without the window (refused from an automation session)
    nfua-welcome --list --json         what the steps would show now
    nfua-welcome --status | --quit | --version

Changes are refused from an automation session: the window then opens as a
preview, and --plan shows what would happen.";

fn fail(msg: &str, rc: i32) -> i32 {
    eprintln!("{APP}: {msg}");
    rc
}

fn dump(v: &Value) {
    if let Ok(s) = serde_json::to_string_pretty(v) {
        println!("{s}");
    }
}

fn opt<'a>(args: &'a [String], name: &str) -> Result<Option<&'a str>, String> {
    if let Some(pos) = args.iter().position(|a| a == name) {
        let Some(val) = args.get(pos + 1) else {
            return Err(format!("{name} needs a value"));
        };
        return Ok(Some(val.as_str()));
    }
    Ok(None)
}

fn has_flag(args: &[String], name: &str) -> bool {
    args.iter().any(|a| a == name)
}

fn choice_from(args: &[String]) -> Result<Choice, String> {
    let mut c = Choice::default();
    if let Some(lays_raw) = opt(args, "--layouts")? {
        let layouts: Vec<String> = lays_raw.split(',').map(str::to_string).collect();
        let variants: Vec<String> = opt(args, "--variants")?
            .unwrap_or("")
            .split(',')
            .map(str::to_string)
            .collect();
        let switch = opt(args, "--switch")?.unwrap_or("keep").to_string();
        let system = has_flag(args, "--system-keyboard");
        c.keyboard = Some(KeyboardChoice {
            layouts,
            variants,
            switch,
            system,
        });
    }

    let mut look = LookChoice::default();
    let mut has_look = false;
    if let Some(p) = opt(args, "--preset")? {
        look.preset = p.to_string();
        has_look = true;
    }
    if let Some(m) = opt(args, "--mode")? {
        look.mode = Some(m.to_string());
        has_look = true;
    }
    if let Some(a) = opt(args, "--accent")? {
        look.accent = Some(a.to_string());
        has_look = true;
    }
    if let Some(v) = opt(args, "--accent-surfaces")? {
        match v {
            "yes" => look.accent_surfaces = Some(true),
            "no" => look.accent_surfaces = Some(false),
            _ => return Err("--accent-surfaces yes|no".to_string()),
        }
        has_look = true;
    }
    if let Some(us) = opt(args, "--ui-style")? {
        look.ui_style = Some(us.to_string());
        has_look = true;
    }
    if let Some(s) = opt(args, "--style")? {
        look.style = Some(s.to_string());
        has_look = true;
    }
    if let Some(w) = opt(args, "--wallpaper")? {
        look.wallpaper = Some(w.to_string());
        has_look = true;
    }
    if let Some(lw) = opt(args, "--live-wallpaper")? {
        look.live_wallpaper = Some(lw.to_string());
        has_look = true;
    }
    if let Some(f) = opt(args, "--folder-icons")? {
        look.folder_icons = Some(f.to_string());
        has_look = true;
    }
    if let Some(cr_raw) = opt(args, "--corner-radius")? {
        let cr: i32 = cr_raw
            .trim()
            .parse()
            .map_err(|_| "corner_radius must be one of: 0, 4, 8, 12".to_string())?;
        look.corner_radius = Some(cr);
        has_look = true;
    }
    if has_look {
        c.look = Some(look);
    }

    if let Some(ex_raw) = opt(args, "--extras")? {
        c.extras = Some(vec![ex_raw.to_string()]);
    }
    if let Some(apps_raw) = opt(args, "--apps")? {
        c.apps = Some(vec![apps_raw.to_string()]);
    }

    let has_br = has_flag(args, "--browser")
        || has_flag(args, "--default-browser")
        || has_flag(args, "--pin-browser");
    if has_br {
        let Some(bid) = opt(args, "--browser")? else {
            return Err("--default-browser / --pin-browser needs --browser ID".to_string());
        };
        if bid.is_empty() {
            return Err("--default-browser / --pin-browser needs --browser ID".to_string());
        }
        c.browser = Some(BrowserChoice {
            id: bid.to_string(),
            set_default: has_flag(args, "--default-browser"),
            pin: has_flag(args, "--pin-browser"),
        });
    }
    c.system = system_choice_from(args)?;
    if has_flag(args, "--os-update") {
        let pkgs = match args.iter().position(|a| a == "--os-update").and_then(|i| args.get(i + 1)) {
            Some(v) if !v.starts_with("--") => vec![v.clone()],
            _ => Vec::new(),
        };
        c.os_update = Some(os_update::OsUpdateChoice { packages: pkgs });
    }
    Ok(c)
}

fn num_opt(args: &[String], name: &str) -> Result<Option<u32>, String> {
    match opt(args, name)? {
        None => Ok(None),
        Some(v) => v
            .trim()
            .trim_end_matches('%')
            .parse::<u32>()
            .map(Some)
            .map_err(|_| format!("{name} needs a whole number")),
    }
}

/// `--refresh-rate`, `--display-scale`, `--power ...`, `--scroll-lines`, `--cursor-size`,
/// `--numlock`, `--audio-sink` (step 3, Display & Power).
fn system_choice_from(args: &[String]) -> Result<Option<SystemChoice>, String> {
    let mut sc = SystemChoice::default();
    if let Some(r) = opt(args, "--refresh-rate")? {
        let rate: f64 = r
            .trim()
            .trim_end_matches("Hz")
            .trim()
            .parse()
            .map_err(|_| "--refresh-rate needs a number of Hz".to_string())?;
        // The monitor is filled in from `xrandr --query` by `system_setup::normal`.
        sc.display = Some(DisplayChoice { output: String::new(), width: 0, height: 0, rate });
    }
    sc.scale = num_opt(args, "--display-scale")?;
    let custom_given = ["--screen-off", "--sleep", "--lock"].iter().any(|f| has_flag(args, f));
    match opt(args, "--power")? {
        Some(p) => {
            let mut pc = PowerChoice::preset(p);
            if p == "custom" {
                pc.screen_off = num_opt(args, "--screen-off")?.unwrap_or(10);
                pc.sleep = num_opt(args, "--sleep")?.unwrap_or(30);
                pc.lock = opt(args, "--lock")?.unwrap_or("sleep").to_string();
            } else if custom_given {
                return Err("--screen-off / --sleep / --lock go with --power custom".to_string());
            }
            sc.power = Some(pc);
        }
        None if custom_given => {
            return Err("--screen-off / --sleep / --lock go with --power custom".to_string());
        }
        None => {}
    }
    sc.scroll_lines = num_opt(args, "--scroll-lines")?;
    sc.cursor_size = num_opt(args, "--cursor-size")?;
    if let Some(v) = opt(args, "--numlock")? {
        sc.numlock = Some(match v {
            "on" | "yes" | "true" => true,
            "off" | "no" | "false" => false,
            _ => return Err("--numlock on|off".to_string()),
        });
    }
    if let Some(v) = opt(args, "--audio-sink")? {
        sc.audio_sink = Some(v.to_string());
    }
    Ok((!sc.is_empty()).then_some(sc))
}

fn stopped_state() -> serde_json::Map<String, Value> {
    let mut m = serde_json::Map::new();
    m.insert("visible".into(), json!(false));
    m.insert("marker".into(), marker::read().unwrap_or(Value::Null));
    m.insert("gate".into(), json!(safety::gate()));
    m.insert("show_at_startup".into(), json!(!marker::exists()));
    m
}

fn run_cli(args: Vec<String>) -> i32 {
    // Ultra-fast path: `--first-sign-in` exits immediately after a single stat() when marker exists.
    if args.len() == 1 && args[0] == "--first-sign-in" && marker::exists() {
        return 0;
    }

    if matches!(args.first().map(String::as_str), Some("--help" | "-h")) {
        println!("{HELP_TEXT}");
        return 0;
    }
    if args.first().map(String::as_str) == Some("--version") {
        println!("{APP} {VERSION}");
        return 0;
    }

    let sock = ipc::socket_path(APP, false);
    if let Some(first) = args.first().map(String::as_str) {
        if cli::HOOKS.contains(&first) {
            let cfg_file = paths::config_dir(CFG_APP)
                .unwrap_or_else(|_| marker::folder())
                .join("settings.json");
            let keys = KeyTable::new();
            let mut out = io::stdout();
            let mut err = io::stderr();
            if let Some(rc) = cli::run_hooks(
                &args,
                APP,
                &keys,
                Some(&sock),
                &cfg_file,
                true,
                stopped_state,
                || ipc::lock_pid(APP),
                &mut out,
                &mut err,
            ) {
                return rc;
            }
        }
    }

    if args.first().map(String::as_str) == Some("--quit") {
        match ipc::ask(&sock, "QUIT", Duration::from_secs(2)) {
            ipc::AskResult::Reply(_) => println!("OK"),
            _ => println!("not running"),
        }
        return 0;
    }

    if args.first().map(String::as_str) == Some("--reset") {
        if let Some(why) = safety::gate() {
            dump(&json!({ "done": false, "why": why }));
            return 1;
        }
        match marker::reset() {
            Ok(was_there) => {
                dump(&json!({
                    "done": true,
                    "was_there": was_there,
                    "marker": marker::path().to_string_lossy(),
                }));
                return 0;
            }
            Err(e) => {
                dump(&json!({ "done": false, "why": e.0 }));
                return 1;
            }
        }
    }

    if args.first().map(String::as_str) == Some("--list") {
        if !has_flag(&args, "--json") {
            return fail("--list needs --json (the only output form)", 2);
        }
        let ui_styles: Vec<Value> = studio::UI_STYLES
            .iter()
            .map(|u| {
                json!({
                    "id": u.id,
                    "title": u.title,
                    "desc": u.desc,
                })
            })
            .collect();
        let live_wallpapers: Vec<Value> = studio::LIVE_WALLPAPERS
            .iter()
            .map(|lw| {
                json!({
                    "id": lw.id,
                    "title": lw.title,
                    "subtitle": lw.subtitle,
                })
            })
            .collect();
        let styles: Vec<Value> = studio::STYLES
            .iter()
            .map(|s| {
                json!({
                    "id": s.id,
                    "title": s.title,
                    "subtitle": s.subtitle,
                    "desc": s.desc,
                    "startmenu_layout": s.startmenu_layout,
                })
            })
            .collect();
        let folder_styles: Vec<Value> = studio::FOLDER_STYLES
            .iter()
            .map(|f| json!({ "id": f.id, "title": f.title, "icon_style": f.icon_style }))
            .collect();
        let corner_radii: Vec<Value> = studio::CORNER_RADII
            .iter()
            .map(|c| json!({ "value": c.value, "title": c.title }))
            .collect();
        let switch_keys: Vec<Value> = keyboard::SWITCH_KEYS
            .iter()
            .map(|(k, n)| json!([k, n]))
            .collect();
        dump(&json!({
            "marker": marker::read(),
            "marker_path": marker::path().to_string_lossy(),
            "gate": safety::gate(),
            "network": network::now(false),
            "keyboard": keyboard::now(),
            "switch_keys": switch_keys,
            "system": system_setup::now(),
            "look": studio::now(),
            "ui_styles": ui_styles,
            "styles": styles,
            "folder_styles": folder_styles,
            "corner_radii": corner_radii,
            "wallpapers": studio::wallpapers(),
            "live_wallpapers": live_wallpapers,
            "accents": studio::ACCENTS,
            "extras": extras::now(),
            "starter": starter::now(),
            "restore": restore::now(),
            "gpu": gpu::nvidia_driver_status(None),
        }));
        return 0;
    }

    if matches!(args.first().map(String::as_str), Some("--plan" | "--finish")) {
        let is_finish = args[0] == "--finish";
        let rest = &args[1..];
        let c = match choice_from(rest).and_then(|ch| finish::normal(&ch)) {
            Ok(ch) => ch,
            Err(e) => return fail(&e, 2),
        };
        if !is_finish {
            match finish::plan(&c, None) {
                Ok(mut p) => {
                    let lines = finish::text(&p);
                    p["text"] = json!(lines);
                    dump(&p);
                    return 0;
                }
                Err(e) => return fail(&e, 2),
            }
        }
        if !has_flag(rest, "--yes") {
            return fail("--finish changes your settings: add --yes", 2);
        }
        match finish::run(&c, |_p, _w| {}) {
            Ok(res) => {
                dump(&res);
                return 0;
            }
            Err(e) => {
                dump(&json!({ "done": false, "why": e.0 }));
                return 1;
            }
        }
    }

    // Parse GUI options: --first-sign-in, --standalone, --shot, --step, --theme, --scale
    let mut first_sign_in = false;
    let mut standalone = false;
    let mut initial_step: Option<usize> = None;
    let mut theme_override: Option<bool> = None;
    let mut scale_override: Option<f32> = None;
    let mut shot_path: Option<PathBuf> = None;

    let mut i = 0;
    while i < args.len() {
        match args[i].as_str() {
            "--first-sign-in" => first_sign_in = true,
            "--standalone" => standalone = true,
            "--step" => {
                i += 1;
                let Some(v) = args.get(i) else {
                    return fail("--step needs a value", 2);
                };
                match v.parse::<usize>() {
                    Ok(n) if n <= 6 => initial_step = Some(n),
                    _ => return fail("--step must be 0..6", 2),
                }
            }
            "--theme" => {
                i += 1;
                let Some(v) = args.get(i) else {
                    return fail("--theme needs dark or light", 2);
                };
                match v.as_str() {
                    "light" => theme_override = Some(true),
                    "dark" => theme_override = Some(false),
                    _ => return fail("--theme must be dark or light", 2),
                }
            }
            "--scale" => {
                i += 1;
                let Some(v) = args.get(i) else {
                    return fail("--scale needs a numeric value", 2);
                };
                match v.parse::<f32>() {
                    Ok(s) if s.is_finite() && (0.5..=4.0).contains(&s) => scale_override = Some(s),
                    _ => return fail("--scale must be between 0.5 and 4.0", 2),
                }
            }
            "--shot" => {
                i += 1;
                let Some(v) = args.get(i) else {
                    return fail("--shot needs a file path", 2);
                };
                shot_path = Some(PathBuf::from(v));
            }
            other => {
                return fail(&format!("unknown arguments: {other} (see --help)"), 2);
            }
        }
        i += 1;
    }

    if first_sign_in {
        if safety::gate().is_some() {
            println!("{APP}: started from an automation session: no first sign-in setup here.");
            return 0;
        }
        if safety::is_live_session() {
            println!("{APP}: the live session: no first sign-in setup here (it shows after the installation).");
            return 0;
        }
        if env::var("DISPLAY").map(|d| d.is_empty()).unwrap_or(true) {
            return fail("no screen", 1);
        }
    }

    if shot_path.is_none() {
        match ipc::ask(&sock, "SHOW", Duration::from_secs(2)) {
            ipc::AskResult::Reply(_) => return 0,
            ipc::AskResult::NoReply => {
                return fail("the running copy does not answer", 1);
            }
            ipc::AskResult::NoServer => {}
        }
    }

    ui::run_gui(UiOptions {
        first_sign_in,
        standalone,
        initial_step,
        theme_override,
        scale_override,
        shot_path,
    })
}

pub fn __nfua_applet_main() -> std::process::ExitCode {
    std::process::Termination::report(__nfua_orig_main())
}

/// Command-line arguments as UTF-8; a non-UTF-8 argument is a usage error (exit 2), never
/// a panic like `env::args()`.
fn utf8_args(raw: impl Iterator<Item = std::ffi::OsString>) -> Result<Vec<String>, String> {
    raw.map(|a| {
        a.into_string()
            .map_err(|bad| format!("argument is not valid UTF-8: {}", bad.to_string_lossy()))
    })
    .collect()
}

fn __nfua_orig_main() -> ExitCode {
    let args = match utf8_args(env::args_os().skip(1)) {
        Ok(a) => a,
        Err(bad) => return ExitCode::from(fail(&bad, 2) as u8),
    };
    let code = run_cli(args);
    ExitCode::from((code & 0xff) as u8)
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::keyboard::KeyboardState;
    use std::fs;
    use std::sync::Mutex;

    // Serialize env-mutating tests
    static ENV_LOCK: Mutex<()> = Mutex::new(());

    #[test]
    fn test_network_terse_and_errors() {
        let parts = network::split_terse(r"*:My\:Home:82:WPA2");
        assert_eq!(parts, vec!["*", "My:Home", "82", "WPA2"]);

        let raw = " :Cafe:45:Open\n*:HomeNet:78:WPA2\n :HomeNet:92:WPA2\n :Strong:95:WPA3\n";
        let rows = network::parse_networks(raw);
        assert_eq!(rows.len(), 3);
        assert_eq!(rows[0].ssid, "HomeNet");
        assert!(rows[0].in_use);
        assert_eq!(rows[1].ssid, "Strong");
        assert_eq!(rows[2].ssid, "Cafe");

        assert!(network::is_secured_security("WPA2"));
        assert!(!network::is_secured_security("Open"));
        assert!(!network::is_secured_security("--"));
        assert!(network::translate_error("802-11-wireless-security.psk: invalid", "Home")
            .contains("Incorrect Wi-Fi password for Home"));
        assert!(network::translate_error("Wi-Fi is disabled", "Home")
            .contains("Wi-Fi is turned off"));
    }

    #[test]
    fn test_gpu_sysfs_detection() {
        let dir = env::temp_dir().join(format!("nfua-rust-lab-gpu-test-{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        let dev = dir.join("sys/bus/pci/devices/0000:01:00.0");
        fs::create_dir_all(&dev).unwrap();
        fs::write(dev.join("vendor"), "0x10de\n").unwrap();
        fs::write(dev.join("device"), "0x2782\n").unwrap();
        fs::write(dev.join("class"), "0x030000\n").unwrap();
        let fake_drv = dir.join("sys/bus/pci/drivers/nouveau");
        fs::create_dir_all(&fake_drv).unwrap();
        std::os::unix::fs::symlink(&fake_drv, dev.join("driver")).unwrap();

        let st = gpu::nvidia_driver_status(Some(&dir));
        assert!(st.warning);
        assert_eq!(st.drivers, vec!["nouveau"]);
        assert!(gpu::banner_message(&st).contains("nouveau"));
        assert!(gpu::guide_text(Some(&st)).contains("nvidia-driver-595-open"));

        // Rebind to nvidia -> warning clears
        let _ = fs::remove_file(dev.join("driver"));
        let nv_drv = dir.join("sys/bus/pci/drivers/nvidia");
        fs::create_dir_all(&nv_drv).unwrap();
        std::os::unix::fs::symlink(&nv_drv, dev.join("driver")).unwrap();
        let st2 = gpu::nvidia_driver_status(Some(&dir));
        assert!(!st2.warning);
        assert!(st2.drivers.is_empty());

        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn test_keyboard_catalog_and_plan() {
        let dir = env::temp_dir().join(format!("nfua-rust-lab-kb-test-{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        let rules = dir.join("evdev.lst");
        fs::write(
            &rules,
            "! layout\n  us  English (US)\n  ua  Ukrainian\n  zz  Zzzland\n  custom  A user-defined custom Layout\n\
             ! variant\n  phonetic  ua: Ukrainian (phonetic)\n\
             ! option\n  grp:alt_shift_toggle  Alt+Shift\n",
        )
        .unwrap();
        let cat = keyboard::catalog(Some(&rules));
        assert_eq!(cat.layouts.len(), 3); // custom stripped
        let ord = keyboard::ordered_layouts(&cat.layouts);
        assert_eq!(ord[0].0, "us");
        assert_eq!(ord[1].0, "ua");
        assert_eq!(ord[2].0, "zz");
        assert_eq!(keyboard::layout_name("ua", "phonetic", &cat), "Ukrainian (phonetic)");

        // Test /etc/default/keyboard reader & start_layouts
        let sys_kb = dir.join("keyboard");
        fs::write(&sys_kb, "XKBMODEL=\"pc105\"\nXKBLAYOUT=\"us,ua\"\nXKBVARIANT=\",\"\n").unwrap();
        let sysd = keyboard::system_default(Some(&sys_kb));
        assert_eq!(sysd.layouts, vec!["us", "ua"]);
        let st = KeyboardState {
            system: sysd,
            session: keyboard::SessionXkb {
                model: "pc105".into(),
                layouts: vec!["us".into()],
                variants: vec!["".into()],
                options: vec!["compose:menu".into(), "caps:swapescape".into(), "grp:alt_shift_toggle".into()],
                ok: true,
            },
            switch: "grp:alt_shift_toggle".into(),
            ..Default::default()
        };
        let (sl, _sv) = keyboard::start_layouts(&st);
        assert_eq!(sl, vec!["us"], "the layouts in use come before the system default");
        let (sl, _sv) = keyboard::start_layouts(&KeyboardState { session: Default::default(), ..st.clone() });
        assert_eq!(sl, vec!["us", "ua"], "then the system default");

        // The recommended switch key comes first.
        assert_eq!(keyboard::SWITCH_KEYS[0], ("ctrl_shift_release", "Ctrl+Shift (on release)"));
        assert!(keyboard::SWITCH_KEYS.iter().any(|(k, _)| *k == "alt_shift_release"));

        // Ctrl+Shift on release: saved for every sign-in, no grp: option live, the session is told.
        let ch = KeyboardChoice {
            layouts: vec!["us".into(), "ua".into()],
            variants: vec!["".into(), "".into()],
            switch: "ctrl_shift_release".into(),
            system: true,
        };
        let p = keyboard::plan(&ch, Some(&st)).unwrap();
        assert_eq!(p.switch, "ctrl_shift_release");
        let save = p.steps[0].save.as_ref().expect("keyboard.json is written first");
        assert_eq!(save["layouts"], serde_json::json!(["us", "ua"]));
        assert_eq!(save["switch"], serde_json::json!("ctrl_shift_release"));
        assert!(save.get("options").is_none(), "no saved options: the session keeps the server's");
        assert!(p.steps[0].what.contains("variants: the standard ones"), "{}", p.steps[0].what);
        let live = &p.steps.iter().find(|s| s.argv.first().map(String::as_str) == Some("setxkbmap")).unwrap().argv;
        assert_eq!(
            live,
            &["setxkbmap", "-model", "pc105", "-layout", "us,ua", "-variant", ",", "-option", "", "-option", "compose:menu,caps:swapescape"]
        );
        let tell = p.steps.iter().find(|s| s.argv == ["nfua-sessiond", "--reload-keyboard"]).unwrap();
        assert!(tell.best_effort);
        assert!(p.steps.iter().all(|s| s.argv.first().map(String::as_str) != Some("xfconf-query")));
        let sys = p.steps.iter().find(|s| s.dbus.as_deref() == Some("locale1.SetX11Keyboard")).unwrap();
        assert_eq!(sys.args.as_ref().unwrap()[3], "grp:ctrl_shift_toggle", "the sign-in screen has no release switch");
        assert!(p.red.iter().any(|r| r.contains("administrator password")));

        // An XKB switch key goes into the live options; "keep" keeps the current one.
        let ch_var = KeyboardChoice {
            layouts: vec!["us".into(), "ua".into()],
            variants: vec!["".into(), "phonetic".into()],
            switch: "keep".into(),
            system: false,
        };
        let pv = keyboard::plan(&ch_var, Some(&st)).unwrap();
        assert!(pv.steps[0].what.contains("variants: standard, phonetic"), "{}", pv.steps[0].what);
        assert_eq!(pv.switch, "grp:alt_shift_toggle");
        let live = &pv.steps[1].argv;
        assert_eq!(live.last().unwrap(), "compose:menu,caps:swapescape,grp:alt_shift_toggle");
        assert!(!pv.steps.iter().any(|s| s.dbus.is_some()));

        // Saved options and model stay; "none" leaves no switch key.
        let saved = keyboard::SavedKeyboard {
            layouts: vec!["us".into(), "de".into()],
            variants: vec!["".into(), "".into()],
            switch: "alt_shift_release".into(),
            options: Some(vec!["compose:menu".into()]),
            model: "pc104".into(),
        };
        let with_file = KeyboardState { saved: Some(saved.clone()), switch: "alt_shift_release".into(), ..st.clone() };
        assert_eq!(keyboard::start_layouts(&with_file).0, vec!["us", "de"], "the saved layouts come first");
        let none = KeyboardChoice { layouts: vec!["us".into(), "de".into()], variants: vec![], switch: "none".into(), system: false };
        let pn = keyboard::plan(&none, Some(&with_file)).unwrap();
        let save = pn.steps[0].save.as_ref().unwrap();
        assert_eq!((save["switch"].as_str(), save["model"].as_str()), (Some(""), Some("pc104")));
        assert_eq!(save["options"], serde_json::json!(["compose:menu"]));
        assert_eq!(
            pn.steps[1].argv,
            ["setxkbmap", "-model", "pc104", "-layout", "us,de", "-variant", ",", "-option", "", "-option", "compose:menu"]
        );
        assert!(pn.notes.iter().any(|n| n.contains("taskbar")));

        // keyboard.json is read back as written.
        let kb_file = dir.join("keyboard.json");
        fs::write(&kb_file, serde_json::to_string(&saved).unwrap()).unwrap();
        assert_eq!(keyboard::saved_now(Some(&kb_file)), Some(saved));
        fs::write(&kb_file, r#"{"layouts": ["us", "ua"]}"#).unwrap();
        let k = keyboard::saved_now(Some(&kb_file)).unwrap();
        assert_eq!((k.switch.as_str(), k.variants.len()), ("ctrl_shift_release", 2), "the session's default switch");
        assert_eq!(keyboard::current_switch(Some(&k), &st.session), "ctrl_shift_release");
        assert_eq!(keyboard::current_switch(None, &st.session), "grp:alt_shift_toggle");
        assert_eq!(keyboard::current_switch(None, &Default::default()), "ctrl_shift_release");

        // Invalid layout rejected
        let bad = KeyboardChoice {
            layouts: vec!["bad;rm".into()],
            variants: vec![],
            switch: "keep".into(),
            system: false,
        };
        assert!(keyboard::normal(&bad).is_err());
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn test_studio_validation_and_mapping() {
        assert_eq!(studio::startmenu_layout_for_style("classic"), Some("classic"));
        assert_eq!(studio::startmenu_layout_for_style("modern"), Some("modern"));
        assert_eq!(studio::icon_style_for_folder_style("classic"), Some("line"));
        assert_eq!(studio::icon_style_for_folder_style("esports"), Some("sharp"));

        let ok = LookChoice {
            mode: Some("dark".into()),
            accent: Some("#0078D7".into()),
            style: Some("modern".into()),
            folder_icons: Some("esports".into()),
            corner_radius: Some(8),
            ..Default::default()
        };
        let norm = studio::normal(&ok).unwrap();
        assert_eq!(norm.accent.as_deref(), Some("#0078d7"));
        assert_eq!(norm.corner_radius, Some(8));

        let bad_hex = LookChoice {
            accent: Some("red".into()),
            ..Default::default()
        };
        assert!(studio::normal(&bad_hex).is_err());

        let bad_cr = LookChoice {
            corner_radius: Some(5),
            ..Default::default()
        };
        assert!(studio::normal(&bad_cr).is_err());
    }

    #[test]
    fn test_extras_and_starter_validation() {
        assert_eq!(
            extras::normal(&["voice,codecs".into(), "voice".into()]).unwrap(),
            vec!["voice", "codecs"]
        );
        assert!(extras::normal(&["bad/id".into()]).is_err());

        let hk = extras::speech_hotkeys_for(&["voice".into()], None);
        assert!(hk.iter().any(|(k, c)| k == "<Super>c" && c == "nfua-voice"));
        assert!(hk.iter().any(|(k, c)| k == "Menu" && c == "nfua-voice"));
        assert!(hk.iter().any(|(k, c)| k == "<Super>h" && c == "nfua-dictate"));

        assert_eq!(
            starter::normal_apps(&["steam,discord".into()]).unwrap(),
            vec!["steam", "discord"]
        );
        assert!(starter::normal_apps(&["not-a-real-app".into()]).is_err());
        let br = starter::normal_browser(Some(&BrowserChoice {
            id: "firefox".into(),
            set_default: true,
            pin: true,
        }))
        .unwrap()
        .unwrap();
        assert_eq!(br.id, "firefox");
        assert!(starter::normal_browser(Some(&BrowserChoice {
            id: "nonexistent".into(),
            set_default: false,
            pin: false,
        }))
        .is_err());
    }

    #[test]
    fn test_cli_choice_parser_and_plan_text() {
        let args: Vec<String> = [
            "--layouts",
            "us,ua",
            "--switch",
            "grp:alt_shift_toggle",
            "--mode",
            "dark",
            "--accent",
            "#0078d7",
            "--accent-surfaces",
            "yes",
            "--style",
            "modern",
            "--folder-icons",
            "esports",
            "--corner-radius",
            "8",
            "--apps",
            "steam,discord",
            "--browser",
            "firefox",
            "--default-browser",
            "--pin-browser",
        ]
        .iter()
        .map(|s| (*s).to_string())
        .collect();
        let ch = choice_from(&args).unwrap();
        let norm = finish::normal(&ch).unwrap();
        assert_eq!(norm.keyboard.as_ref().unwrap().layouts, vec!["us", "ua"]);
        assert_eq!(norm.look.as_ref().unwrap().style.as_deref(), Some("modern"));
        assert_eq!(norm.look.as_ref().unwrap().corner_radius, Some(8));
        assert_eq!(norm.apps.as_ref().unwrap(), &vec!["steam", "discord"]);
        assert!(norm.browser.as_ref().unwrap().set_default);
        assert!(norm.browser.as_ref().unwrap().pin);

        // Plan text formatting for skipped parts
        let empty_plan = json!({
            "parts": {
                "keyboard": { "skipped": true },
                "look": { "skipped": true },
                "extras": { "skipped": true }
            }
        });
        let lines = finish::text(&empty_plan);
        assert_eq!(
            lines,
            vec![
                "Keyboard: left as it is.",
                "Look: left as it is.",
                "Components: none picked."
            ]
        );
    }

    #[test]
    fn test_marker_and_fence_isolation() {
        let _g = ENV_LOCK.lock().unwrap();
        let tmp = env::temp_dir().join(format!("nfua-rust-lab-marker-{}", std::process::id()));
        let _ = fs::remove_dir_all(&tmp);
        fs::create_dir_all(&tmp).unwrap();

        let prev_cfg = env::var_os("XDG_CONFIG_HOME");
        let prev_h = env::var_os("NFUA_HARNESS");
        let prev_f = env::var_os("NFUA_WELCOME_FENCE");
        env::set_var("XDG_CONFIG_HOME", tmp.join(".config"));
        env::set_var("NFUA_HARNESS", "1");
        env::set_var("NFUA_WELCOME_FENCE", &tmp);

        assert!(!marker::exists());
        assert!(marker::read().is_none());
        let w = marker::write("shown", None).unwrap();
        assert_eq!(w.get("how").and_then(|v| v.as_str()), Some("shown"));
        assert!(marker::exists());
        assert_eq!(
            marker::read().unwrap().get("how").and_then(|v| v.as_str()),
            Some("shown")
        );
        assert!(marker::reset().unwrap());
        assert!(!marker::exists());

        // Outside fence must be refused
        assert!(safety::check_write(std::path::Path::new("/tmp/outside-fence-check")).is_err());

        // Restore env
        match prev_cfg {
            Some(v) => env::set_var("XDG_CONFIG_HOME", v),
            None => env::remove_var("XDG_CONFIG_HOME"),
        }
        match prev_h {
            Some(v) => env::set_var("NFUA_HARNESS", v),
            None => env::remove_var("NFUA_HARNESS"),
        }
        match prev_f {
            Some(v) => env::set_var("NFUA_WELCOME_FENCE", v),
            None => env::remove_var("NFUA_WELCOME_FENCE"),
        }
        let _ = fs::remove_dir_all(&tmp);
    }

    #[test]
    fn test_palette_dark_and_light() {
        let dark = draw::Palette::for_mode(false, Some("#e81123"));
        assert_eq!(dark.accent, (0xe8, 0x11, 0x23));
        assert_eq!(dark.stage, (0x06, 0x07, 0x09));
        assert_eq!(dark.card, (0x12, 0x15, 0x1c));
        assert_eq!(dark.tok.r_card, 12);
        assert_eq!(dark.tok.r_pill, 999);

        let light = draw::Palette::for_mode(true, Some("#0078d7"));
        assert_eq!(light.accent, (0x00, 0x78, 0xd7));
        assert_eq!(light.stage, (0xf5, 0xf6, 0xf9));
        assert_eq!(light.card, (0xff, 0xff, 0xff));
    }

    #[test]
    fn test_ui_style_and_live_wallpaper_roundtrip_preserves_siblings() {
        use nfua_common_rs::theme::UiStyle;

        let _g = ENV_LOCK.lock().unwrap();
        let tmp = env::temp_dir().join(format!(
            "nfua-rust-lab-welcome-uistyle-{}",
            std::process::id()
        ));
        let _ = fs::remove_dir_all(&tmp);
        fs::create_dir_all(&tmp).unwrap();

        let prev_cfg = env::var_os("XDG_CONFIG_HOME");
        let prev_h = env::var_os("NFUA_HARNESS");
        let prev_f = env::var_os("NFUA_WELCOME_FENCE");
        let prev_ro = env::var_os("NFUA_WELCOME_READONLY");
        let prev_th = env::var_os("NFUA_SHELL_THEME_FILE");
        let prev_us = env::var_os("NFUA_SHELL_UI_STYLE");

        let cfg_home = tmp.join(".config");
        let shell_dir = cfg_home.join("nfua/shell");
        let desk_dir = cfg_home.join("nfua/desktop");
        fs::create_dir_all(&shell_dir).unwrap();
        fs::create_dir_all(&desk_dir).unwrap();
        let theme_path = shell_dir.join("theme.json");
        let desk_path = desk_dir.join("config.json");

        env::set_var("XDG_CONFIG_HOME", &cfg_home);
        env::set_var("NFUA_HARNESS", "1");
        env::set_var("NFUA_WELCOME_FENCE", &tmp);
        env::set_var("NFUA_SHELL_THEME_FILE", &theme_path);
        env::remove_var("NFUA_SHELL_UI_STYLE");

        // Seed theme.json with apps, shell, accent, and an extra sibling key
        fs::write(
            &theme_path,
            r##"{"apps":"dark","shell":"dark","accent":"#e81123","custom_flag":true}"##,
        )
        .unwrap();
        assert_eq!(nfua_common_rs::theme::read_ui_style_from(&theme_path), UiStyle::Classic);

        // Switch to Modern and verify all sibling keys are preserved
        studio::merge_ui_style_file(&theme_path, UiStyle::Modern).unwrap();
        assert_eq!(nfua_common_rs::theme::read_ui_style_from(&theme_path), UiStyle::Modern);
        let raw: Value = serde_json::from_str(&fs::read_to_string(&theme_path).unwrap()).unwrap();
        assert_eq!(raw.get("ui_style"), Some(&json!("modern")));
        assert_eq!(raw.get("apps"), Some(&json!("dark")));
        assert_eq!(raw.get("shell"), Some(&json!("dark")));
        assert_eq!(raw.get("accent"), Some(&json!("#e81123")));
        assert_eq!(raw.get("custom_flag"), Some(&json!(true)));

        // Switch back to Classic and verify sibling keys remain intact
        studio::merge_ui_style_file(&theme_path, UiStyle::Classic).unwrap();
        assert_eq!(nfua_common_rs::theme::read_ui_style_from(&theme_path), UiStyle::Classic);
        let raw2: Value = serde_json::from_str(&fs::read_to_string(&theme_path).unwrap()).unwrap();
        assert_eq!(raw2.get("ui_style"), Some(&json!("classic")));
        assert_eq!(raw2.get("accent"), Some(&json!("#e81123")));
        assert_eq!(raw2.get("custom_flag"), Some(&json!(true)));

        // Outside fence must be refused
        assert!(
            studio::merge_ui_style_file(std::path::Path::new("/tmp/outside-fence-theme.json"), UiStyle::Modern)
                .is_err()
        );

        // Read-only gate must refuse gated write_ui_style
        env::set_var("NFUA_WELCOME_READONLY", "1");
        assert!(studio::write_ui_style(UiStyle::Modern).is_err());
        assert_eq!(nfua_common_rs::theme::read_ui_style_from(&theme_path), UiStyle::Classic);

        // Live wallpaper roundtrip preserves nested wallpaper siblings in desktop/config.json
        fs::write(
            &desk_path,
            r#"{"wallpaper":{"mode":"picture","image":"/tmp/a.png"},"show_icons":true}"#,
        )
        .unwrap();
        assert_eq!(studio::read_live_wallpaper_from(&desk_path), "off");
        studio::merge_live_wallpaper_file(&desk_path, "aurora-silk").unwrap();
        assert_eq!(studio::read_live_wallpaper_from(&desk_path), "aurora-silk");
        let draw_cfg: Value = serde_json::from_str(&fs::read_to_string(&desk_path).unwrap()).unwrap();
        assert_eq!(draw_cfg["wallpaper"]["live"], json!("aurora-silk"));
        assert_eq!(draw_cfg["wallpaper"]["mode"], json!("picture"));
        assert_eq!(draw_cfg["wallpaper"]["image"], json!("/tmp/a.png"));
        assert_eq!(draw_cfg["show_icons"], json!(true));
        studio::merge_live_wallpaper_file(&desk_path, "Polyhedra").unwrap();
        assert_eq!(studio::read_live_wallpaper_from(&desk_path), "polyhedra");
        let draw_cfg: Value = serde_json::from_str(&fs::read_to_string(&desk_path).unwrap()).unwrap();
        assert_eq!(draw_cfg["wallpaper"]["live"], json!("polyhedra"));
        assert_eq!(draw_cfg["wallpaper"]["mode"], json!("picture"));
        assert!(studio::merge_live_wallpaper_file(&desk_path, "kepler-ish").is_err());

        // CLI parser & validation for --ui-style and --live-wallpaper
        let cli_args: Vec<String> = [
            "--ui-style",
            "modern",
            "--live-wallpaper",
            "starfield",
        ]
        .iter()
        .map(|s| (*s).to_string())
        .collect();
        let parsed = finish::normal(&choice_from(&cli_args).unwrap()).unwrap();
        let lk = parsed.look.unwrap();
        assert_eq!(lk.ui_style.as_deref(), Some("modern"));
        assert_eq!(lk.live_wallpaper.as_deref(), Some("starfield"));

        // Restore env
        let restore = |k: &str, v: Option<std::ffi::OsString>| match v {
            Some(val) => env::set_var(k, val),
            None => env::remove_var(k),
        };
        restore("XDG_CONFIG_HOME", prev_cfg);
        restore("NFUA_HARNESS", prev_h);
        restore("NFUA_WELCOME_FENCE", prev_f);
        restore("NFUA_WELCOME_READONLY", prev_ro);
        restore("NFUA_SHELL_THEME_FILE", prev_th);
        restore("NFUA_SHELL_UI_STYLE", prev_us);
        let _ = fs::remove_dir_all(&tmp);
    }

    #[test]
    fn test_corner_radius_and_wallpaper_written_directly_to_config() {
        let _g = ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let tmp = env::temp_dir().join(format!("nfua-welcome-corners-{}", std::process::id()));
        let _ = fs::remove_dir_all(&tmp);
        fs::create_dir_all(&tmp).unwrap();
        let prev_cfg = env::var_os("XDG_CONFIG_HOME");
        let prev_h = env::var_os("NFUA_HARNESS");
        let prev_f = env::var_os("NFUA_WELCOME_FENCE");
        let cfg_home = tmp.join(".config");
        env::set_var("XDG_CONFIG_HOME", &cfg_home);
        env::set_var("NFUA_HARNESS", "1");
        env::set_var("NFUA_WELCOME_FENCE", &tmp);

        // Window corners: frames/config.json -> corner_radius, siblings kept.
        let frames = studio::frames_config_path();
        assert!(frames.ends_with("nfua/frames/config.json"), "{}", frames.display());
        assert!(frames.starts_with(&cfg_home));
        assert_eq!(studio::read_corner_radius_from(&frames), 0, "missing file = square");
        fs::create_dir_all(frames.parent().unwrap()).unwrap();
        fs::write(&frames, r##"{"button_side":"right","corner_radius":0,"title_active":"#000000"}"##).unwrap();
        studio::merge_corner_radius_file(&frames, 8).unwrap();
        assert_eq!(studio::read_corner_radius_from(&frames), 8);
        let v: Value = serde_json::from_str(&fs::read_to_string(&frames).unwrap()).unwrap();
        assert_eq!(v["corner_radius"], json!(8));
        assert_eq!(v["button_side"], json!("right"));
        assert_eq!(v["title_active"], json!("#000000"));
        assert_eq!(studio::current_corner_radius(), (true, 8), "read back without the old frames tool");
        assert!(studio::merge_corner_radius_file(&frames, 5).is_err(), "only 0 / 4 / 8 / 12");
        assert_eq!(studio::read_corner_radius_from(&frames), 8);
        // Fenced: nothing outside the test folder is written.
        let outside = env::temp_dir().join("nfua-welcome-outside-fence.json");
        assert!(studio::merge_corner_radius_file(&outside, 4).is_err());
        assert!(!outside.exists());

        // Desktop picture: desktop/config.json -> wallpaper.mode=picture + wallpaper.image.
        let desk = studio::desktop_config_path();
        fs::create_dir_all(desk.parent().unwrap()).unwrap();
        fs::write(&desk, r##"{"wallpaper":{"mode":"color","color":"#102030","live":"starfield"},"show_icons":true}"##).unwrap();
        studio::merge_wallpaper_file(&desk, "/usr/share/backgrounds/nfua/nfua-ember-ridge-4k.jpg").unwrap();
        let d: Value = serde_json::from_str(&fs::read_to_string(&desk).unwrap()).unwrap();
        assert_eq!(d["wallpaper"]["mode"], json!("picture"));
        assert_eq!(d["wallpaper"]["image"], json!("/usr/share/backgrounds/nfua/nfua-ember-ridge-4k.jpg"));
        assert_eq!(d["wallpaper"]["color"], json!("#102030"));
        assert_eq!(d["wallpaper"]["live"], json!("starfield"));
        assert_eq!(d["show_icons"], json!(true));
        assert!(studio::merge_wallpaper_file(&desk, "  ").is_err());

        // A picture alone is not a Studio preset (applies without NFUA Studio installed).
        let only_wp = studio::LookChoice { wallpaper: Some("x".into()), ..Default::default() };
        assert!(!studio::has_studio_parts(&only_wp));
        assert!(!studio::is_empty(&only_wp));
        let only_cr = studio::LookChoice { corner_radius: Some(4), ..Default::default() };
        assert!(!studio::is_empty(&only_cr));

        // The plan names the frames file and the window-manager reload, not the old tool.
        let plan = studio::plan(&only_cr).unwrap();
        assert_eq!(plan["corner_radius"]["available"], json!(true));
        assert_eq!(plan["corner_radius"]["reload"], json!(["nfua-wm", "--reload"]));
        assert!(plan["corner_radius"]["file"].as_str().unwrap().ends_with("frames/config.json"));

        let restore = |k: &str, v: Option<std::ffi::OsString>| match v {
            Some(val) => env::set_var(k, val),
            None => env::remove_var(k),
        };
        restore("XDG_CONFIG_HOME", prev_cfg);
        restore("NFUA_HARNESS", prev_h);
        restore("NFUA_WELCOME_FENCE", prev_f);
        let _ = fs::remove_dir_all(&tmp);
    }

    #[test]
    fn test_wifi_password_never_on_the_command_line() {
        let (argv, input) = network::connect_command("Home Net", Some("s3cr3t pass"));
        assert!(argv.iter().all(|a| !a.contains("s3cr3t")), "{argv:?}");
        assert!(!argv.contains(&"password"));
        assert!(argv.contains(&"--ask"));
        assert_eq!(argv.last(), Some(&"Home Net"));
        assert_eq!(input.as_deref(), Some("s3cr3t pass\n"));

        // Open network (or an empty field): plain connect, nothing on stdin, no prompt.
        for pw in [None, Some("")] {
            let (argv, input) = network::connect_command("Cafe", pw);
            assert_eq!(argv, vec!["nmcli", "dev", "wifi", "connect", "Cafe"]);
            assert!(input.is_none());
        }
    }

    #[test]
    fn test_run_with_input_feeds_stdin_and_never_hangs() {
        let _g = ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        if safety::which("cat").is_none() || safety::which("true").is_none() {
            return;
        }
        let r = safety::run_with_input(&["cat"], Some(b"secret-line\n"), 5, true).unwrap();
        assert_eq!(r.code, 0);
        assert_eq!(r.stdout, "secret-line\n");

        // A child that never reads its stdin, fed more than a pipe buffer: no deadlock.
        let big = vec![b'x'; 1 << 20];
        let t0 = std::time::Instant::now();
        let r = safety::run_with_input(&["true"], Some(&big), 5, true).unwrap();
        assert_eq!(r.code, 0);
        assert!(t0.elapsed() < Duration::from_secs(4));

        // Plain `run` keeps stdin closed (EOF at once).
        let r = safety::run(&["cat"], 5, true).unwrap();
        assert_eq!(r.code, 0);
        assert!(r.stdout.is_empty());
    }

    #[test]
    fn test_non_utf8_arguments_are_a_usage_error_not_a_panic() {
        use std::os::unix::ffi::OsStringExt;
        let good = vec![std::ffi::OsString::from("--status")];
        assert_eq!(utf8_args(good.into_iter()).unwrap(), vec!["--status"]);
        let bad = vec![
            std::ffi::OsString::from("--layouts"),
            std::ffi::OsString::from_vec(vec![b'u', b's', 0xff, 0xfe]),
        ];
        let err = utf8_args(bad.into_iter()).unwrap_err();
        assert!(err.contains("not valid UTF-8"), "{err}");
    }

    #[test]
    fn test_catalog_offers_no_russian_language_layouts() {
        let dir = env::temp_dir().join(format!("nfua-welcome-ru-filter-{}", std::process::id()));
        let _ = fs::remove_dir_all(&dir);
        fs::create_dir_all(&dir).unwrap();
        let rules = dir.join("evdev.lst");
        fs::write(
            &rules,
            "! layout\n  us              English (US)\n  ua              Ukrainian\n  ru              Russian\n  by              Belarusian\n\n! variant\n  rus             us: Russian (US, phonetic)\n  phonetic        ua: Ukrainian (phonetic)\n  ru              by: Russian (Belarus)\n  latin           by: Belarusian (Latin)\n  tt              ru: Tatar\n",
        )
        .unwrap();
        let cat = keyboard::catalog(Some(&rules));
        let ids: Vec<&str> = cat.layouts.iter().map(|(k, _)| k.as_str()).collect();
        assert_eq!(ids, vec!["us", "ua", "by"]);
        let all_names = cat
            .layouts
            .iter()
            .map(|(_, n)| n.clone())
            .chain(cat.variants.values().flatten().map(|(_, n)| n.clone()))
            .collect::<Vec<_>>();
        assert!(all_names.iter().all(|n| !n.to_ascii_lowercase().contains("russian")), "{all_names:?}");
        assert_eq!(cat.variants.get("ua").map(Vec::len), Some(1));
        assert_eq!(cat.variants.get("by").map(Vec::len), Some(1));
        assert!(keyboard::is_russian_language("  Russian (legacy)"));
        assert!(!keyboard::is_russian_language("Belarusian"));
        assert!(!keyboard::is_russian_language("Rus"));
        assert!(!keyboard::is_russian_language(""));
        let _ = fs::remove_dir_all(&dir);
    }

    #[test]
    fn test_marker_survives_corrupt_empty_and_non_object_files() {
        let _g = ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let tmp = env::temp_dir().join(format!("nfua-welcome-marker-chaos-{}", std::process::id()));
        let _ = fs::remove_dir_all(&tmp);
        let prev = env::var_os("XDG_CONFIG_HOME");
        env::set_var("XDG_CONFIG_HOME", &tmp);
        fs::create_dir_all(marker::folder()).unwrap();
        for body in ["", "{", "[1,2]", "null", "\u{0}\u{ff}garbage"] {
            fs::write(marker::path(), body).unwrap();
            let v = marker::read().expect("a present marker file always reads as Some");
            assert!(v.is_object(), "{body:?} -> {v}");
        }
        fs::write(marker::path(), [0xffu8, 0xfe, 0x00]).unwrap();
        assert_eq!(marker::read().unwrap()["how"], "unknown");
        match prev {
            Some(v) => env::set_var("XDG_CONFIG_HOME", v),
            None => env::remove_var("XDG_CONFIG_HOME"),
        }
        let _ = fs::remove_dir_all(&tmp);
    }

    #[test]
    fn test_display_power_and_update_cli_plan_text() {
        let args: Vec<String> = [
            "--display-scale", "150%", "--power", "custom", "--screen-off", "15", "--sleep", "60",
            "--lock", "screen-off", "--scroll-lines", "5", "--cursor-size", "48", "--numlock", "off",
            "--audio-sink", "alsa_output.analog-stereo", "--os-update",
        ]
        .iter()
        .map(|s| (*s).to_string())
        .collect();
        let ch = finish::normal(&choice_from(&args).unwrap()).unwrap();
        let sys = ch.system.as_ref().unwrap();
        assert_eq!(sys.scale, Some(150));
        let pw = sys.power.as_ref().unwrap();
        assert_eq!((pw.preset.as_str(), pw.screen_off, pw.sleep, pw.lock.as_str()), ("custom", 15, 60, "screen-off"));
        assert_eq!((sys.scroll_lines, sys.cursor_size, sys.numlock), (Some(5), Some(48), Some(false)));
        assert_eq!(ch.os_update.as_ref().unwrap().packages, os_update::OS_PACKAGES);

        // Explicit packages after --os-update; bad values are usage errors
        let a2: Vec<String> = ["--os-update", "nfua-release", "--power", "always-on"].iter().map(|s| (*s).to_string()).collect();
        assert_eq!(finish::normal(&choice_from(&a2).unwrap()).unwrap().os_update.unwrap().packages, vec!["nfua-release"]);
        for bad in [
            &["--screen-off", "5"][..],
            &["--power", "always-on", "--sleep", "15"],
            &["--display-scale", "110"],
            &["--numlock", "maybe"],
            &["--os-update", "bash"],
        ] {
            let a: Vec<String> = bad.iter().map(|s| (*s).to_string()).collect();
            assert!(choice_from(&a).and_then(|c| finish::normal(&c)).is_err(), "{bad:?}");
        }
        // No step-3 flags -> step 3 is left alone
        assert!(choice_from(&["--mode".to_string(), "dark".to_string()]).unwrap().system.is_none());

        // Finish plan text: new parts sit in wizard order
        let p = json!({
            "parts": {
                "keyboard": { "skipped": true },
                "system": { "steps": [
                    { "what": "refresh rate: HDMI-1 at 2560\u{d7}1440 -> 144 Hz", "argv": ["xrandr"] },
                    { "what": "display scale: 150% (new apps and the next sign-in)", "file": "/x", "set": {} }
                ] },
                "look": { "skipped": true },
                "extras": { "skipped": true },
                "os_update": os_update::plan(&os_update::OsUpdateChoice { packages: vec!["nfua-shell-rs".into()] }),
            }
        });
        let lines = finish::text(&p);
        assert_eq!(lines[0], "Keyboard: left as it is.");
        assert_eq!(lines[1], "Display & Power:");
        assert!(lines[2].contains("144 Hz") && lines[3].contains("150%"));
        assert_eq!(lines[4], "Look: left as it is.");
        let upd = lines.iter().position(|l| l.starts_with("NFUA OS update (last")).unwrap();
        assert!(lines[upd + 2].contains("upgrade nfua-shell-rs (apt-get install --only-upgrade)"), "{lines:?}");
        assert!(lines.iter().any(|l| l.starts_with("  ! NFUA OS update: asks for the administrator password")));

        let skipped = json!({ "parts": { "system": { "steps": [] }, "os_update": { "skipped": true } } });
        let l2 = finish::text(&skipped);
        assert!(l2.contains(&"Display & Power: left as it is.".to_string()));
        assert!(l2.contains(&"NFUA OS update: not now.".to_string()));
    }

    #[test]
    fn test_new_steps_never_change_the_machine_from_an_automation_session() {
        let _g = ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let prev = env::var_os("NFUA_AUTOMATION");
        env::set_var("NFUA_AUTOMATION", "1");
        assert!(safety::gate().is_some());
        let sc = system_setup::SystemChoice {
            power: Some(PowerChoice::preset("always-on")),
            audio_sink: Some("alsa_output.analog-stereo".into()),
            ..Default::default()
        };
        assert!(system_setup::apply(&sc, |_| {}).is_err(), "Display & Power refused");
        assert!(os_update::apply(&os_update::OsUpdateChoice::default(), |_| {}).is_err(), "OS update refused");
        let c = Choice { system: Some(sc), os_update: Some(Default::default()), ..Default::default() };
        assert!(finish::run(&c, |_, _| {}).is_err(), "Finish refused");
        assert!(system_setup::play_test("alsa_output.analog-stereo").is_err(), "no test sound either");
        // Program steps are refused even when called one by one
        let step = system_setup::Step { what: "x".into(), argv: vec!["xset".into(), "-dpms".into()], ..Default::default() };
        assert!(system_setup::run_step(&step).is_err());
        match prev {
            Some(v) => env::set_var("NFUA_AUTOMATION", v),
            None => env::remove_var("NFUA_AUTOMATION"),
        }
    }

    #[test]
    fn test_display_power_files_persist_inside_the_test_fence_only() {
        let _g = ENV_LOCK.lock().unwrap_or_else(|e| e.into_inner());
        let tmp = env::temp_dir().join(format!("nfua-welcome-sys-persist-{}", std::process::id()));
        let _ = fs::remove_dir_all(&tmp);
        fs::create_dir_all(tmp.join("power")).unwrap();
        let prev_h = env::var_os("NFUA_HARNESS");
        let prev_f = env::var_os("NFUA_WELCOME_FENCE");
        env::set_var("NFUA_HARNESS", "1");
        env::set_var("NFUA_WELCOME_FENCE", &tmp);

        let power = tmp.join("power/config.json");
        fs::write(&power, r#"{"plan":"balanced","button":"ask","plan_timeouts":{"balanced":{"display_off":3}}}"#).unwrap();
        let files = system_setup::Files {
            scale: tmp.join("shell/scale.json"),
            power: power.clone(),
            lockscreen: tmp.join("lockscreen/config.json"),
            session: tmp.join("session/config.json"),
            scroll: tmp.join("scroll/config.json"),
            display_mode: tmp.join("settings/display-mode.json"),
        };
        let c = system_setup::SystemChoice {
            scale: Some(125),
            power: Some(PowerChoice { preset: "custom".into(), screen_off: 30, sleep: 120, lock: "screen-off".into() }),
            scroll_lines: Some(8),
            cursor_size: Some(48),
            numlock: Some(true),
            ..Default::default()
        };
        for st in system_setup::plan_with(&c, &files, false).iter().filter(|s| s.file.is_some()) {
            system_setup::run_step(st).unwrap();
        }
        let read = |p: &std::path::Path| -> Value { serde_json::from_str(&fs::read_to_string(p).unwrap()).unwrap() };
        let pw = read(&power);
        assert_eq!((pw["display_off"].as_u64(), pw["sleep_after_battery"].as_u64()), (Some(30), Some(120)));
        assert_eq!((pw["lock_on_idle"].as_bool(), pw["wakeup_password"].as_bool()), (Some(true), Some(true)));
        assert_eq!(pw["button"], json!("ask"), "other power keys are kept");
        assert!(pw["plan_timeouts"]["balanced"].get("display_off").is_none(), "per-plan override cleared");
        assert_eq!(read(&files.lockscreen)["idle_minutes"], json!(30));
        assert_eq!(read(&files.scale)["scale"], json!(1.25));
        assert_eq!(read(&files.scroll)["lines"], json!(8));
        let sess = read(&files.session);
        assert_eq!((sess["cursor_size"].as_u64(), sess["numlock"].as_bool()), (Some(60), Some(true)), "48 at 125 %");

        // A file step aimed outside the fence is refused
        let out = system_setup::Step {
            what: "x".into(),
            file: Some("/tmp/nfua-welcome-outside-fence.json".into()),
            set: Some(serde_json::Map::new()),
            ..Default::default()
        };
        assert!(system_setup::run_step(&out).is_err());
        assert!(!std::path::Path::new("/tmp/nfua-welcome-outside-fence.json").exists());

        match prev_h {
            Some(v) => env::set_var("NFUA_HARNESS", v),
            None => env::remove_var("NFUA_HARNESS"),
        }
        match prev_f {
            Some(v) => env::set_var("NFUA_WELCOME_FENCE", v),
            None => env::remove_var("NFUA_WELCOME_FENCE"),
        }
        let _ = fs::remove_dir_all(&tmp);
    }
}
