//! The streaming install engine.
//!
//! [`run_install`] validates the plan, then runs the steps of [`STAGES`] in order, sending a
//! [`ProgressEvent`] for every change (the wizard draws them, the CLI prints them). Every
//! program call goes through an [`Exec`]: [`RealExec`] runs it, [`DryExec`] only records it, so a
//! dry run walks the very same code path without writing anything.
//!
//! Safety:
//! - the plan must pass [`validate_plan`];
//! - real runs need root and refuse to start in an automation environment (`CLAUDECODE`,
//!   `CLAUDE_CODE_ENTRYPOINT` or `NFUA_TEST` set);
//! - every mount goes through a [`MountGuard`] that unmounts in reverse order on success, error
//!   and panic (a panic hook also covers `panic = "abort"` builds).

use crate::plan::{validate_plan, InstallPlan, RootFs, TargetMode};
use crate::postinstall::{self as pi, ConfigInputs, FstabSpec, GpuDriverDecision};
use crate::probe::{partition_number, partition_path, SystemProbe, ESP_PARTTYPE, LINUX_PARTTYPE};
use serde::{Deserialize, Serialize};
use std::io::{BufReader, Read, Write};
use std::path::{Path, PathBuf};
use std::process::{Command, Stdio};
use std::sync::mpsc::Sender;
use std::sync::Mutex;
use std::time::{Duration, Instant};

/// One progress update.
#[derive(Debug, Clone, PartialEq, Serialize, Deserialize)]
pub struct ProgressEvent {
    /// Index into [`STAGES`].
    pub step_idx: usize,
    pub step_count: usize,
    /// Stage title (one of [`STAGES`]).
    pub stage: String,
    /// What happens right now.
    pub detail: String,
    /// Whole install, 0..=100.
    pub percent: f32,
    /// Copy speed while the system is copied.
    pub speed_mbs: Option<f32>,
    /// Seconds left of the copy.
    pub eta_secs: Option<u32>,
    /// Last event of the run (success or failure).
    pub done: bool,
    pub error: Option<String>,
}

/// Stage titles and their share of the whole bar (sums to 100).
pub const STAGES: &[(&str, f32)] = &[
    ("Preparing", 1.0),
    ("Partitioning", 2.0),
    ("Formatting", 2.0),
    ("Mounting", 1.0),
    ("Checking EFI partition", 1.0),
    ("Copying system files", 60.0),
    ("Configuring system", 5.0),
    ("Creating user account", 2.0),
    ("Removing live session", 8.0),
    ("Applying hardware defaults", 3.0),
    ("Installing boot loader", 13.0),
    ("Finishing", 2.0),
];

/// Prefix of the target's mount point (the profile's `target_prefix`; `install-step` refuses any
/// other target).
pub const TARGET_PREFIX: &str = "/tmp/nfua-setup-root-";

fn csprng_u64() -> u64 {
    let mut bytes = [0u8; 8];
    // SAFETY: valid buffer passed to kernel getrandom(2).
    let got = unsafe { libc::getrandom(bytes.as_mut_ptr() as *mut libc::c_void, bytes.len(), 0) };
    if got == bytes.len() as isize {
        return u64::from_le_bytes(bytes);
    }
    let nanos = std::time::SystemTime::now()
        .duration_since(std::time::UNIX_EPOCH)
        .map_or(0, |d| d.as_nanos() as u64);
    nanos ^ ((std::process::id() as u64) << 32) ^ 0x9e37_79b9_7f4a_7c15
}

/// Where the target is mounted: `/tmp/nfua-setup-root-<random-hex>`.
pub fn default_target_dir() -> PathBuf {
    PathBuf::from(format!("{TARGET_PREFIX}{:016x}", csprng_u64()))
}

/// Atomically create a private `0700` temporary directory via `mkdtemp(3)`.
pub fn create_private_temp_dir(prefix: &str) -> Result<PathBuf, String> {
    use std::os::unix::ffi::OsStringExt;
    let mut tmpl = prefix.as_bytes().to_vec();
    tmpl.extend_from_slice(b"XXXXXX\0");
    // SAFETY: `tmpl` is a valid NUL-terminated mutable buffer ending in six `'X'` bytes.
    let res = unsafe { libc::mkdtemp(tmpl.as_mut_ptr() as *mut libc::c_char) };
    if res.is_null() {
        return Err(format!("mkdtemp({prefix}): {}", std::io::Error::last_os_error()));
    }
    tmpl.pop(); // strip trailing NUL
    Ok(PathBuf::from(std::ffi::OsString::from_vec(tmpl)))
}

/// Ensure a mount point exists as an un-symlinked `0700` directory owned by `geteuid()`, returning
/// `Ok(true)` if we freshly created it.
fn ensure_private_mount_dir(dir: &Path) -> Result<bool, String> {
    use std::os::unix::fs::{DirBuilderExt, MetadataExt, PermissionsExt};
    // SAFETY: geteuid has no preconditions.
    let my_uid = unsafe { libc::geteuid() };
    match std::fs::symlink_metadata(dir) {
        Ok(md) => {
            if md.file_type().is_symlink() || !md.is_dir() {
                return Err(format!("Unsafe target mount path {} (must be a private directory)", dir.display()));
            }
            if md.uid() != my_uid {
                return Err(format!("Unsafe owner on target mount path {}", dir.display()));
            }
            if std::fs::read_dir(dir).map(|mut r| r.next().is_some()).unwrap_or(false) {
                return Err(format!("{} is not empty (left mounted by an earlier run?)", dir.display()));
            }
            std::fs::set_permissions(dir, std::fs::Permissions::from_mode(0o700))
                .map_err(|e| format!("chmod 0700 {}: {e}", dir.display()))?;
            Ok(false)
        }
        Err(e) if e.kind() == std::io::ErrorKind::NotFound => {
            std::fs::DirBuilder::new()
                .mode(0o700)
                .create(dir)
                .map_err(|er| format!("mkdir 0700 {}: {er}", dir.display()))?;
            Ok(true)
        }
        Err(e) => Err(format!("stat {}: {e}", dir.display())),
    }
}

/// The live system's installer steps (README 6).
pub const STEP_COMMAND: &str = "/usr/libexec/nfua-live/install-step";
/// The installer profile of the live system.
pub const SETUP_PROFILE: &str = "/usr/share/nfua-live/setup-profile.json";
/// Steps `install-step` runs, in order, with their default time limits (seconds).
pub const STEP_TIMEOUTS: &[(&str, u64)] = &[
    ("espcheck", 86400),
    ("clock", 600),
    ("bootpkg", 1800),
    ("removelive", 1800),
    ("gpudriver", 1800),
    ("defaults", 1800),
    ("finish", 1800),
];

/// The live system's `install-step` when it is there and executable.
pub fn detect_step_command() -> Option<PathBuf> {
    use std::os::unix::fs::PermissionsExt;
    let p = Path::new(STEP_COMMAND);
    let meta = std::fs::metadata(p).ok()?;
    (meta.is_file() && meta.permissions().mode() & 0o111 != 0).then(|| p.to_path_buf())
}

/// The `step_timeouts` of the profile (defaults for what it does not name).
pub fn step_timeouts(profile: Option<&str>) -> Vec<(String, u64)> {
    let v: Option<serde_json::Value> = profile.and_then(|t| serde_json::from_str(t).ok());
    STEP_TIMEOUTS
        .iter()
        .map(|(n, d)| {
            let t = v.as_ref().and_then(|v| v.get("step_timeouts")?.get(*n)?.as_u64()).filter(|t| *t > 0).unwrap_or(*d);
            (n.to_string(), t)
        })
        .collect()
}

/// Options beyond the plan.
#[derive(Debug, Clone)]
pub struct RunOptions {
    pub dry_run: bool,
    /// Dry run only: pause per simulated step (for watching the wizard animate).
    pub dry_step_delay: Duration,
    /// Mount point of the target (`/tmp/nfua-setup-root-<pid>`).
    pub target_dir: PathBuf,
    /// The live system's `install-step` (real runs use it when set; the built-in steps
    /// otherwise).
    pub step_command: Option<PathBuf>,
    /// Also go through `step_command` in a dry run (recorded, never run): for tests.
    pub steps_in_dry_run: bool,
    /// Time limit of each `install-step` step.
    pub step_timeouts: Vec<(String, u64)>,
}

impl Default for RunOptions {
    fn default() -> Self {
        let delay = std::env::var("NFUA_SETUP_DRY_DELAY_MS").ok().and_then(|v| v.parse().ok()).unwrap_or(0);
        RunOptions {
            dry_run: false,
            dry_step_delay: Duration::from_millis(delay),
            target_dir: default_target_dir(),
            step_command: detect_step_command(),
            steps_in_dry_run: false,
            step_timeouts: step_timeouts(std::fs::read_to_string(SETUP_PROFILE).ok().as_deref()),
        }
    }
}

/// The line printed before each `install-step` step (the ISO's install test reads it).
pub fn step_line(cmd: &Path, step: &str, target: &Path) -> String {
    format!("nfua-setup: run {} {step} {}", cmd.display(), target.display())
}

/// What a run did (for tests and the CLI's `--dry-run` listing).
#[derive(Debug, Clone, Default, Serialize)]
pub struct RunReport {
    /// Every program call, as a shell-like line.
    pub commands: Vec<String>,
    /// Every file written into the target (dry run: would be written).
    pub files: Vec<String>,
    /// Notes and warnings (also in the target's install log).
    pub log: Vec<String>,
}

/// An automation environment (refuses real disk writes).
pub fn automation_env() -> bool {
    ["CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "NFUA_TEST"].iter().any(|v| std::env::var_os(v).is_some_and(|x| !x.is_empty()))
}

// ---------------------------------------------------------------------------------------------
// program execution

/// Runs programs (or pretends to).
pub trait Exec {
    /// Run to completion, return stdout. `stdin` is fed when given.
    fn run(&mut self, prog: &str, args: &[&str], stdin: Option<&str>) -> Result<String, String>;
    /// Run to completion accepting any exit status listed in `ok_codes`, returning `(code, stdout)`.
    fn run_allow_codes(
        &mut self,
        prog: &str,
        args: &[&str],
        stdin: Option<&str>,
        ok_codes: &[i32],
    ) -> Result<(i32, String), String> {
        let _ = ok_codes;
        self.run(prog, args, stdin).map(|s| (0, s))
    }
    /// Run, handing every stdout line / `\r` segment to `line` as it arrives.
    fn run_lines(&mut self, prog: &str, args: &[&str], line: &mut dyn FnMut(&str)) -> Result<(), String>;
    fn is_dry(&self) -> bool;
    fn record(&self) -> &[String];
    /// [`Exec::run_lines`] with a time limit (the process is ended when it runs longer).
    fn run_lines_timeout(&mut self, prog: &str, args: &[&str], _limit: Duration, line: &mut dyn FnMut(&str)) -> Result<(), String> {
        self.run_lines(prog, args, line)
    }
}

fn cmdline(prog: &str, args: &[&str]) -> String {
    let mut s = prog.to_string();
    for a in args {
        if a.is_empty() || a.contains([' ', '\t', '"', '\'', '\\', '$']) {
            s += &format!(" '{}'", a.replace('\'', "'\\''"));
        } else {
            s.push(' ');
            s += a;
        }
    }
    s
}

/// Runs programs for real.
#[derive(Default)]
pub struct RealExec {
    pub commands: Vec<String>,
}

impl Exec for RealExec {
    fn run(&mut self, prog: &str, args: &[&str], stdin: Option<&str>) -> Result<String, String> {
        self.run_allow_codes(prog, args, stdin, &[0]).map(|(_, s)| s)
    }

    fn run_allow_codes(
        &mut self,
        prog: &str,
        args: &[&str],
        stdin: Option<&str>,
        ok_codes: &[i32],
    ) -> Result<(i32, String), String> {
        // never log a password fed on stdin
        self.commands.push(cmdline(prog, args));
        let mut c = Command::new(prog);
        c.args(args).stdout(Stdio::piped()).stderr(Stdio::piped()).stdin(if stdin.is_some() { Stdio::piped() } else { Stdio::null() });
        let mut child = c.spawn().map_err(|e| format!("{prog}: {e}"))?;
        if let Some(data) = stdin {
            if let Some(mut si) = child.stdin.take() {
                si.write_all(data.as_bytes()).map_err(|e| format!("{prog}: stdin: {e}"))?;
            }
        }
        let out = child.wait_with_output().map_err(|e| format!("{prog}: {e}"))?;
        let code = out.status.code().unwrap_or(-1);
        let stdout = String::from_utf8_lossy(&out.stdout).into_owned();
        if out.status.success() || (out.status.code().is_some() && ok_codes.contains(&code)) {
            Ok((code, stdout))
        } else {
            let err = String::from_utf8_lossy(&out.stderr);
            let src = if err.trim().is_empty() { stdout.as_str() } else { err.as_ref() };
            let tail: Vec<&str> = src.lines().rev().take(6).collect::<Vec<_>>().into_iter().rev().collect();
            Err(format!("{} failed ({}): {}", cmdline(prog, args), out.status, tail.join(" | ")))
        }
    }

    fn run_lines(&mut self, prog: &str, args: &[&str], line: &mut dyn FnMut(&str)) -> Result<(), String> {
        self.run_lines_limited(prog, args, None, line)
    }

    fn run_lines_timeout(&mut self, prog: &str, args: &[&str], limit: Duration, line: &mut dyn FnMut(&str)) -> Result<(), String> {
        self.run_lines_limited(prog, args, Some(limit), line)
    }

    fn is_dry(&self) -> bool {
        false
    }

    fn record(&self) -> &[String] {
        &self.commands
    }
}

impl RealExec {
    fn run_lines_limited(&mut self, prog: &str, args: &[&str], limit: Option<Duration>, line: &mut dyn FnMut(&str)) -> Result<(), String> {
        self.commands.push(cmdline(prog, args));
        let mut cmd = Command::new(prog);
        cmd.args(args).stdin(Stdio::null()).stdout(Stdio::piped()).stderr(Stdio::piped());
        if limit.is_some() {
            // its own process group, so the watchdog ends the step's children too
            use std::os::unix::process::CommandExt;
            cmd.process_group(0);
        }
        let mut child = cmd.spawn().map_err(|e| format!("{prog}: {e}"))?;
        // the watchdog ends a step that runs past its limit (TERM, then KILL)
        let (stop_tx, stop_rx) = std::sync::mpsc::channel::<()>();
        let timed_out = std::sync::Arc::new(std::sync::atomic::AtomicBool::new(false));
        let watchdog = limit.map(|lim| {
            let pid = child.id() as libc::pid_t;
            let flag = timed_out.clone();
            std::thread::spawn(move || {
                if stop_rx.recv_timeout(lim) == Err(std::sync::mpsc::RecvTimeoutError::Timeout) {
                    flag.store(true, std::sync::atomic::Ordering::SeqCst);
                    // SAFETY: kill on the child's process group; the child is not reaped before stop_tx is sent.
                    unsafe { libc::kill(-pid, libc::SIGTERM) };
                    if stop_rx.recv_timeout(Duration::from_secs(10)).is_err() {
                        unsafe { libc::kill(-pid, libc::SIGKILL) };
                    }
                }
            })
        });
        let mut stderr = child.stderr.take();
        let err_thread = std::thread::spawn(move || {
            let mut s = String::new();
            if let Some(e) = stderr.as_mut() {
                let _ = e.read_to_string(&mut s);
            }
            s
        });
        if let Some(out) = child.stdout.take() {
            let mut r = BufReader::new(out);
            let mut buf = Vec::new();
            loop {
                buf.clear();
                // split on \n and \r (progress bars redraw with \r)
                let mut byte = [0u8; 1];
                let mut got = false;
                while r.read(&mut byte).map_err(|e| format!("{prog}: {e}"))? == 1 {
                    got = true;
                    if byte[0] == b'\n' || byte[0] == b'\r' {
                        break;
                    }
                    buf.push(byte[0]);
                }
                if !buf.is_empty() {
                    line(&String::from_utf8_lossy(&buf));
                }
                if !got {
                    break;
                }
            }
        }
        let status = child.wait().map_err(|e| format!("{prog}: {e}"));
        let _ = stop_tx.send(());
        if let Some(w) = watchdog {
            let _ = w.join();
        }
        let status = status?;
        let err = err_thread.join().unwrap_or_default();
        if timed_out.load(std::sync::atomic::Ordering::SeqCst) {
            Err(format!("{} did not finish within {} s and was stopped", cmdline(prog, args), limit.unwrap_or_default().as_secs()))
        } else if status.success() {
            Ok(())
        } else {
            Err(format!("{} failed ({status}): {}", cmdline(prog, args), err.lines().rev().take(6).collect::<Vec<_>>().join(" | ")))
        }
    }
}

/// Records program calls and answers with plausible output; writes nothing.
#[derive(Default)]
pub struct DryExec {
    pub commands: Vec<String>,
    pub delay: Duration,
}

impl Exec for DryExec {
    fn run(&mut self, prog: &str, args: &[&str], _stdin: Option<&str>) -> Result<String, String> {
        self.commands.push(cmdline(prog, args));
        if !self.delay.is_zero() {
            std::thread::sleep(self.delay / 4);
        }
        let out = match prog {
            "blkid" if args.contains(&"PARTUUID") => "00000000-0000-4000-8000-0000000d7e57\n",
            "blkid" if args.contains(&"TYPE") => "ext4\n",
            "blkid" if args.contains(&"UUID") => {
                if args.last().is_some_and(|d| d.ends_with("cryptroot")) {
                    "11111111-2222-4000-8000-00000000c207\n"
                } else if args.last().is_some_and(|d| d.ends_with('1')) {
                    "D7E5-0001\n"
                } else {
                    "00000000-0000-4000-8000-00000000d7e5\n"
                }
            }
            _ => "",
        };
        Ok(out.to_string())
    }

    fn run_lines(&mut self, prog: &str, args: &[&str], line: &mut dyn FnMut(&str)) -> Result<(), String> {
        self.commands.push(cmdline(prog, args));
        if prog == "unsquashfs" {
            for p in (0..=100).step_by(5) {
                if !self.delay.is_zero() {
                    std::thread::sleep(self.delay / 5);
                }
                line(&p.to_string());
            }
        }
        Ok(())
    }

    fn is_dry(&self) -> bool {
        true
    }

    fn record(&self) -> &[String] {
        &self.commands
    }
}

/// Percent from an unsquashfs progress line: `-percentage` prints bare numbers, the default bar
/// ends with `NN%`.
pub fn parse_unsquashfs_progress(line: &str) -> Option<f32> {
    let t = line.trim();
    if let Ok(n) = t.parse::<f32>() {
        return (0.0..=100.0).contains(&n).then_some(n);
    }
    let before = t.strip_suffix('%')?;
    let num: String = before.chars().rev().take_while(|c| c.is_ascii_digit()).collect::<Vec<_>>().into_iter().rev().collect();
    num.parse::<f32>().ok().filter(|n| (0.0..=100.0).contains(n))
}

/// (speed MB/s, ETA seconds) of a copy that is `pct` done after `elapsed`.
pub fn copy_rate(total_bytes: u64, pct: f32, elapsed: Duration) -> (Option<f32>, Option<u32>) {
    let secs = elapsed.as_secs_f32();
    if total_bytes == 0 || pct <= 0.0 || secs < 0.5 {
        return (None, None);
    }
    let done = total_bytes as f32 * pct / 100.0;
    let speed = done / secs / 1_000_000.0;
    let eta = if pct >= 100.0 { 0.0 } else { secs * (100.0 - pct) / pct };
    (Some(speed), Some(eta.round() as u32))
}

// ---------------------------------------------------------------------------------------------
// mounts

static ACTIVE_MOUNTS: Mutex<Vec<PathBuf>> = Mutex::new(Vec::new());
static ACTIVE_LUKS: Mutex<Vec<String>> = Mutex::new(Vec::new());
static HOOK: std::sync::Once = std::sync::Once::new();

fn umount_path(p: &Path) -> Result<(), String> {
    use std::os::unix::ffi::OsStrExt;
    let c = std::ffi::CString::new(p.as_os_str().as_bytes()).map_err(|e| e.to_string())?;
    // SAFETY: c is a valid NUL-terminated path for the duration of the calls.
    unsafe {
        if libc::umount2(c.as_ptr(), 0) == 0 {
            return Ok(());
        }
        libc::sync();
        std::thread::sleep(Duration::from_millis(300));
        if libc::umount2(c.as_ptr(), 0) == 0 {
            return Ok(());
        }
        if libc::umount2(c.as_ptr(), libc::MNT_DETACH) == 0 {
            return Ok(());
        }
    }
    Err(format!("umount {}: {}", p.display(), std::io::Error::last_os_error()))
}

/// Unmount everything still registered (reverse order) and close open LUKS mappings. Used by the panic hook.
pub fn emergency_unmount_all() {
    let list: Vec<PathBuf> = match ACTIVE_MOUNTS.lock() {
        Ok(mut l) => std::mem::take(&mut *l),
        Err(p) => std::mem::take(&mut *p.into_inner()),
    };
    for p in list.iter().rev() {
        let _ = umount_path(p);
    }
    let luks: Vec<String> = match ACTIVE_LUKS.lock() {
        Ok(mut l) => std::mem::take(&mut *l),
        Err(p) => std::mem::take(&mut *p.into_inner()),
    };
    for name in luks.iter().rev() {
        let _ = Command::new("cryptsetup").args(["close", name]).status();
    }
}

fn install_panic_hook() {
    HOOK.call_once(|| {
        let prev = std::panic::take_hook();
        std::panic::set_hook(Box::new(move |info| {
            emergency_unmount_all();
            prev(info);
        }));
    });
}

/// Tracks mounts and opened LUKS containers; releases them in reverse order when dropped (or on [`MountGuard::release`]).
pub struct MountGuard {
    mounts: Vec<PathBuf>,
    luks: Vec<String>,
    dry: bool,
}

impl MountGuard {
    pub fn new(dry: bool) -> Self {
        if !dry {
            install_panic_hook();
        }
        MountGuard { mounts: Vec::new(), luks: Vec::new(), dry }
    }

    /// Track an opened LUKS mapper device (closed after all mounts are unmounted).
    pub fn track_luks(&mut self, name: &str) {
        self.luks.push(name.to_string());
        if !self.dry {
            if let Ok(mut l) = ACTIVE_LUKS.lock() {
                l.push(name.to_string());
            }
        }
    }

    /// Mount with `mount [args...] <src> <dst>`, creating `dst`; tracked from then on.
    pub fn mount(&mut self, ex: &mut dyn Exec, args: &[&str], src: &str, dst: &Path) -> Result<(), String> {
        if !self.dry {
            std::fs::create_dir_all(dst).map_err(|e| format!("mkdir {}: {e}", dst.display()))?;
        }
        let d = dst.to_string_lossy().to_string();
        let mut all: Vec<&str> = args.to_vec();
        all.push(src);
        all.push(&d);
        ex.run("mount", &all, None)?;
        self.track(dst);
        Ok(())
    }

    fn track(&mut self, dst: &Path) {
        self.mounts.push(dst.to_path_buf());
        if !self.dry {
            if let Ok(mut l) = ACTIVE_MOUNTS.lock() {
                l.push(dst.to_path_buf());
            }
        }
    }

    /// Unmount one tracked path now (and everything mounted after it).
    pub fn unmount_from(&mut self, dst: &Path, ex: &mut dyn Exec) -> Result<(), String> {
        let Some(pos) = self.mounts.iter().position(|m| m == dst) else { return Ok(()) };
        let tail: Vec<PathBuf> = self.mounts.drain(pos..).collect();
        let mut first_err = None;
        for p in tail.iter().rev() {
            if let Err(e) = self.unmount_one(p, ex) {
                first_err.get_or_insert(e);
            }
        }
        first_err.map_or(Ok(()), Err)
    }

    fn unmount_one(&mut self, p: &Path, ex: &mut dyn Exec) -> Result<(), String> {
        if let Ok(mut l) = ACTIVE_MOUNTS.lock() {
            if let Some(i) = l.iter().rposition(|m| m == p) {
                l.remove(i);
            }
        }
        if self.dry {
            ex.run("umount", &[&p.to_string_lossy()], None).map(|_| ())
        } else {
            umount_path(p)
        }
    }

    /// Unmount everything (reverse order); errors are collected, never stop the loop.
    pub fn release(&mut self, mut ex: Option<&mut dyn Exec>) -> Vec<String> {
        let mut errs = Vec::new();
        while let Some(p) = self.mounts.pop() {
            let r = match ex.as_deref_mut() {
                Some(e) => self.unmount_one(&p, e),
                None => {
                    if let Ok(mut l) = ACTIVE_MOUNTS.lock() {
                        if let Some(i) = l.iter().rposition(|m| m == &p) {
                            l.remove(i);
                        }
                    }
                    if self.dry { Ok(()) } else { umount_path(&p) }
                }
            };
            if let Err(e) = r {
                errs.push(e);
            }
        }
        while let Some(name) = self.luks.pop() {
            if !self.dry {
                if let Ok(mut l) = ACTIVE_LUKS.lock() {
                    if let Some(i) = l.iter().rposition(|m| m == &name) {
                        l.remove(i);
                    }
                }
            }
            let r = match ex.as_deref_mut() {
                Some(e) => e.run("cryptsetup", &["close", &name], None).map(|_| ()),
                None if self.dry => Ok(()),
                None => Command::new("cryptsetup")
                    .args(["close", &name])
                    .status()
                    .map_err(|e| format!("cryptsetup close {name}: {e}"))
                    .and_then(|s| if s.success() { Ok(()) } else { Err(format!("cryptsetup close {name} failed ({s})")) }),
            };
            if let Err(e) = r {
                errs.push(e);
            }
        }
        errs
    }

    pub fn mounted(&self) -> &[PathBuf] {
        &self.mounts
    }
}

impl Drop for MountGuard {
    fn drop(&mut self) {
        let _ = self.release(None);
    }
}

// ---------------------------------------------------------------------------------------------
// the run

struct Ctx<'a> {
    plan: &'a InstallPlan,
    probe: &'a SystemProbe,
    ex: &'a mut dyn Exec,
    tx: Sender<ProgressEvent>,
    target: PathBuf,
    step: usize,
    report: RunReport,
    delay: Duration,
    /// The live system's `install-step` and its time limits (None: built-in steps).
    steps: Option<(PathBuf, Vec<(String, u64)>)>,
}

/// Devices the plan works with, after partitioning.
#[derive(Debug, Clone, Default)]
struct Devices {
    root: String,
    /// Raw encrypted partition path when LUKS2 is active (`root` is `/dev/mapper/cryptroot`).
    luks_part: Option<String>,
    format_root: bool,
    /// Separate unencrypted `/boot` partition (`ext4`), used when `encrypt_luks2` is enabled.
    boot: Option<String>,
    format_boot: bool,
    efi: Option<String>,
    format_efi: bool,
    home: Option<String>,
    format_home: bool,
    /// Disk of the system partition (BIOS boot loader goes here).
    disk: String,
}

impl<'a> Ctx<'a> {
    fn dry(&self) -> bool {
        self.ex.is_dry()
    }

    fn base_percent(&self) -> f32 {
        STAGES[..self.step].iter().map(|s| s.1).sum()
    }

    fn emit(&mut self, detail: &str, within: f32, speed: Option<f32>, eta: Option<u32>) {
        let pct = (self.base_percent() + STAGES[self.step].1 * within.clamp(0.0, 1.0)).min(100.0);
        let _ = self.tx.send(ProgressEvent {
            step_idx: self.step,
            step_count: STAGES.len(),
            stage: STAGES[self.step].0.to_string(),
            detail: detail.to_string(),
            percent: pct,
            speed_mbs: speed,
            eta_secs: eta,
            done: false,
            error: None,
        });
        if self.dry() && !self.delay.is_zero() {
            std::thread::sleep(self.delay);
        }
    }

    fn stage(&mut self, idx: usize, detail: &str) {
        self.step = idx;
        self.emit(detail, 0.0, None, None);
    }

    fn note(&mut self, msg: &str) {
        self.report.log.push(msg.to_string());
        self.emit(msg, 0.5, None, None);
    }

    fn run(&mut self, prog: &str, args: &[&str]) -> Result<String, String> {
        self.ex.run(prog, args, None)
    }

    fn t(&self, rel: &str) -> PathBuf {
        self.target.join(rel.trim_start_matches('/'))
    }

    /// Run inside the target (`chroot <target> env DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8 ...`).
    fn chroot(&mut self, args: &[&str], stdin: Option<&str>) -> Result<String, String> {
        let t = self.target.to_string_lossy().to_string();
        let mut all = vec![t.as_str(), "env", "DEBIAN_FRONTEND=noninteractive", "LANG=C.UTF-8"];
        all.extend_from_slice(args);
        self.ex.run("chroot", &all, stdin)
    }

    fn write_file(&mut self, rel: &str, data: &[u8], mode: u32) -> Result<(), String> {
        self.report.files.push(format!("/{}", rel.trim_start_matches('/')));
        if self.dry() {
            return Ok(());
        }
        let p = self.t(rel);
        pi::write_atomic_secure(&p, data, mode)
    }

    fn read_target(&self, rel: &str) -> Option<String> {
        if self.dry() {
            return None;
        }
        std::fs::read_to_string(self.t(rel)).ok()
    }

    fn uses_steps(&self) -> bool {
        self.steps.is_some()
    }

    /// `install-step <step> <target>` on the live side; its output goes to the log and the
    /// progress line. The contract line is printed first.
    fn install_step(&mut self, step: &str, within: f32) -> Result<(), String> {
        let Some((cmd, limits)) = self.steps.clone() else { return Ok(()) };
        let limit = limits.iter().find(|l| l.0 == step).map_or(1800, |l| l.1);
        let line = step_line(&cmd, step, &self.target);
        println!("{line}");
        let _ = std::io::stdout().flush();
        self.report.log.push(line);
        self.emit(&format!("Running the {step} step"), within, None, None);
        let t = self.target.to_string_lossy().to_string();
        let prog = cmd.to_string_lossy().to_string();
        let mut out: Vec<String> = Vec::new();
        let tx = self.tx.clone();
        let (idx, pct) = (self.step, self.base_percent() + STAGES[self.step].1 * within.clamp(0.0, 1.0));
        let r = self.ex.run_lines_timeout(&prog, &[step, &t], Duration::from_secs(limit), &mut |l: &str| {
            out.push(l.to_string());
            let _ = tx.send(ProgressEvent {
                step_idx: idx,
                step_count: STAGES.len(),
                stage: STAGES[idx].0.into(),
                detail: l.chars().take(200).collect(),
                percent: pct,
                speed_mbs: None,
                eta_secs: None,
                done: false,
                error: None,
            });
        });
        self.report.log.extend(out.into_iter().map(|l| format!("install-step {step}: {l}")));
        r.map_err(|e| format!("install-step {step}: {e}"))
    }

    fn blkid(&mut self, tag: &str, dev: &str) -> Result<String, String> {
        let v = self.run("blkid", &["-s", tag, "-o", "value", dev])?.trim().to_string();
        if v.is_empty() {
            return Err(format!("{dev} has no {tag}"));
        }
        Ok(v)
    }
}

/// Validate, then install (or simulate with `dry_run`). Progress goes to `tx`; the last event
/// has `done == true` (with `error` on failure).
pub fn run_install(plan: &InstallPlan, probe: &SystemProbe, dry_run: bool, tx: Sender<ProgressEvent>) -> Result<(), String> {
    let opts = RunOptions { dry_run, ..RunOptions::default() };
    run_install_with(plan, probe, &opts, tx).map(|_| ())
}

/// [`run_install`] with options; returns what was done.
pub fn run_install_with(plan: &InstallPlan, probe: &SystemProbe, opts: &RunOptions, tx: Sender<ProgressEvent>) -> Result<RunReport, String> {
    let fail = |tx: &Sender<ProgressEvent>, step: usize, e: String| {
        let _ = tx.send(ProgressEvent {
            step_idx: step,
            step_count: STAGES.len(),
            stage: STAGES[step].0.into(),
            detail: e.clone(),
            percent: STAGES[..step].iter().map(|s| s.1).sum(),
            speed_mbs: None,
            eta_secs: None,
            done: true,
            error: Some(e.clone()),
        });
        e
    };
    if let Err(errs) = validate_plan(plan, probe) {
        return Err(fail(&tx, 0, format!("The plan was refused: {}", errs.join("; "))));
    }
    if !opts.dry_run {
        if automation_env() {
            return Err(fail(&tx, 0, "Refusing to write to disks in an automation environment (use --dry-run)".into()));
        }
        // SAFETY: geteuid has no preconditions.
        if unsafe { libc::geteuid() } != 0 {
            return Err(fail(&tx, 0, "The installer must run as root to write to disks".into()));
        }
        if !plan.squashfs_path.is_file() {
            return Err(fail(&tx, 0, format!("System image {} not found", plan.squashfs_path.display())));
        }
    }
    if !opts.target_dir.to_string_lossy().starts_with(TARGET_PREFIX) {
        return Err(fail(&tx, 0, format!("The target {} is not below {TARGET_PREFIX}*", opts.target_dir.display())));
    }
    let mut created_target_dir = false;
    if !opts.dry_run {
        created_target_dir = ensure_private_mount_dir(&opts.target_dir).map_err(|e| fail(&tx, 0, e))?;
    }
    let mut real = RealExec::default();
    let mut dry = DryExec { commands: Vec::new(), delay: opts.dry_step_delay };
    let ex: &mut dyn Exec = if opts.dry_run { &mut dry } else { &mut real };
    let mut guard = MountGuard::new(opts.dry_run);
    let mut ctx = Ctx {
        plan,
        probe,
        ex,
        tx: tx.clone(),
        target: opts.target_dir.clone(),
        step: 0,
        report: RunReport::default(),
        delay: opts.dry_step_delay,
        steps: if opts.dry_run && !opts.steps_in_dry_run {
            None
        } else {
            opts.step_command.clone().map(|c| (c, opts.step_timeouts.clone()))
        },
    };
    let result = install(&mut ctx, &mut guard);
    // always: flush the log into the target, sync, unmount (reverse order)
    if !ctx.dry() && guard.mounted().iter().any(|m| m == &ctx.target) {
        use std::os::unix::fs::OpenOptionsExt as _;
        let log = ctx.report.log.join("\n") + "\n";
        if let Ok(mut f) = std::fs::OpenOptions::new()
            .create(true)
            .append(true)
            .mode(0o644)
            .custom_flags(libc::O_NOFOLLOW | libc::O_CLOEXEC)
            .open(ctx.t(pi::INSTALL_LOG))
        {
            let _ = f.write_all(log.as_bytes());
        }
    }
    let _ = ctx.run("sync", &[]);
    let errs = guard.release(Some(&mut *ctx.ex));
    if created_target_dir && !opts.dry_run {
        let _ = std::fs::remove_dir(&ctx.target);
    }
    let mut report = std::mem::take(&mut ctx.report);
    report.commands = ctx.ex.record().to_vec();
    match result {
        Err(e) => Err(fail(&tx, ctx.step, e)),
        Ok(()) if !errs.is_empty() => Err(fail(&tx, ctx.step, format!("Installed, but unmounting failed: {}", errs.join("; ")))),
        Ok(()) => {
            let _ = tx.send(ProgressEvent {
                step_idx: STAGES.len() - 1,
                step_count: STAGES.len(),
                stage: STAGES[STAGES.len() - 1].0.into(),
                detail: if opts.dry_run { "Dry run complete: nothing was written".into() } else { "NFUA OS is installed".into() },
                percent: 100.0,
                speed_mbs: None,
                eta_secs: Some(0),
                done: true,
                error: None,
            });
            Ok(report)
        }
    }
}

fn detect_shared_esp_owner(c: &mut Ctx, esp_dir: &Path, own_root_dev: Option<&str>) -> Option<String> {
    let ub = ci_child(esp_dir, "EFI").and_then(|e| ci_child(&e, pi::EFI_BOOTLOADER_ID))?;
    let cfg = ci_child(&ub, "grub.cfg");
    let has_boot = cfg.is_some() || ci_child(&ub, "shimx64.efi").is_some() || ci_child(&ub, "grubx64.efi").is_some();
    if !has_boot {
        return None;
    }
    let text = cfg.as_ref().and_then(|p| std::fs::read_to_string(p).ok()).unwrap_or_default();
    let mine = own_root_dev
        .and_then(|r| c.blkid("UUID", r).ok())
        .map(|s| s.to_ascii_lowercase())
        .unwrap_or_default();
    let ids = pi::grub_stub_fs_ids(&text);
    if text.is_empty() || text.contains("cryptomount") || ids.is_empty() {
        Some("its partition could not be found out".to_string())
    } else if !mine.is_empty() && ids.contains(&mine) {
        None
    } else {
        ids.iter()
            .find_map(|u| c.ex.run("blkid", &["-U", u], None).ok().map(|s| s.trim().to_string()).filter(|s| !s.is_empty()))
            .or_else(|| Some(format!("UUID {}", ids[0])))
    }
}

/// Pre-flight shared-EFI abort check BEFORE mutating partitions/filesystems so `continue_on_shared_esp == false`
/// stops with zero disk writes.
fn pre_flight_esp_check(c: &mut Ctx, g: &mut MountGuard) -> Result<(), String> {
    if !c.plan.uefi || c.dry() || c.uses_steps() || c.plan.continue_on_shared_esp {
        return Ok(());
    }
    let (efi_part, own_root) = match &c.plan.mode {
        TargetMode::ShrinkAndInstallAlong { efi_part, .. } => (efi_part.as_deref(), None),
        TargetMode::ReplacePartition { root_part, efi_part } => (efi_part.as_deref(), Some(root_part.as_str())),
        TargetMode::Manual { efi_part, format_efi: false, root_part, format_root, .. } => {
            (efi_part.as_deref(), (!format_root).then_some(root_part.as_str()))
        }
        _ => (None, None),
    };
    let Some(efi) = efi_part else { return Ok(()) };
    let tmp = create_private_temp_dir("/tmp/nfua-setup-espcheck-")?;
    let res = (|| -> Result<(), String> {
        g.mount(c.ex, &["-t", "vfat", "-o", "ro,umask=0077"], efi, &tmp)?;
        if let Some(owner) = detect_shared_esp_owner(c, &tmp, own_root) {
            return Err(format!(
                "Installation stopped before any disk changes: the EFI partition {efi} is shared with another system's EFI/ubuntu boot folder (on {owner}). \
                 Install again with continue_on_shared_esp or choose a dedicated EFI partition."
            ));
        }
        Ok(())
    })();
    let uerr = g.unmount_from(&tmp, c.ex);
    let _ = std::fs::remove_dir(&tmp);
    res?;
    uerr
}

fn install(c: &mut Ctx, g: &mut MountGuard) -> Result<(), String> {
    c.stage(0, "Checking the plan");
    pre_flight_esp_check(c, g)?;
    if !c.dry() {
        let live = crate::probe::probe_system()?;
        crate::probe::verify_target_disk_unchanged(c.probe, &live, &c.plan.mode)?;
    }
    let mut dev = partition(c)?;
    format(c, g, &mut dev)?;
    mount_target(c, g, &dev)?;
    esp_check(c, &dev)?;
    copy_system(c)?;
    mount_chroot_fs(c, g)?;
    configure(c, &dev)?;
    create_user(c)?;
    remove_live(c)?;
    install_language_extras(c)?;
    hardware_defaults(c)?;
    boot_loader(c, &dev)?;
    c.stage(11, "Writing everything to disk");
    Ok(())
}

fn partition(c: &mut Ctx) -> Result<Devices, String> {
    c.stage(1, "Preparing partitions");
    match c.plan.mode.clone() {
        TargetMode::EraseDisk { disk } => {
            c.emit(&format!("Erasing {disk}"), 0.1, None, None);
            c.run("wipefs", &["--all", "--force", &disk])?;
            let script = match (c.plan.uefi, c.plan.encrypt_luks2) {
                (true, true) => format!(
                    "label: gpt\nsize={}MiB, type={}, name=\"EFI\"\nsize={}MiB, type={}, name=\"NFUA BOOT\"\ntype={}, name=\"NFUA OS\"\n",
                    crate::plan::ESP_SIZE_MIB,
                    ESP_PARTTYPE.to_ascii_uppercase(),
                    crate::plan::BOOT_SIZE_MIB,
                    LINUX_PARTTYPE.to_ascii_uppercase(),
                    LINUX_PARTTYPE.to_ascii_uppercase()
                ),
                (true, false) => format!(
                    "label: gpt\nsize={}MiB, type={}, name=\"EFI\"\ntype={}, name=\"NFUA OS\"\n",
                    crate::plan::ESP_SIZE_MIB,
                    ESP_PARTTYPE.to_ascii_uppercase(),
                    LINUX_PARTTYPE.to_ascii_uppercase()
                ),
                (false, true) => format!(
                    "label: dos\nsize={}MiB, type=83, bootable\ntype=83\n",
                    crate::plan::BOOT_SIZE_MIB
                ),
                (false, false) => "label: dos\ntype=83, bootable\n".to_string(),
            };
            c.emit(&format!("Writing a new partition table on {disk}"), 0.4, None, None);
            c.ex.run("sfdisk", &["--wipe", "always", "--wipe-partitions", "always", &disk], Some(&script))?;
            c.report.log.push(format!("partition table of {disk}:\n{script}"));
            c.run("partprobe", &[&disk]).ok();
            c.run("udevadm", &["settle", "--timeout=30"])?;
            let (efi, boot, root) = match (c.plan.uefi, c.plan.encrypt_luks2) {
                (true, true) => (Some(partition_path(&disk, 1)), Some(partition_path(&disk, 2)), partition_path(&disk, 3)),
                (true, false) => (Some(partition_path(&disk, 1)), None, partition_path(&disk, 2)),
                (false, true) => (None, Some(partition_path(&disk, 1)), partition_path(&disk, 2)),
                (false, false) => (None, None, partition_path(&disk, 1)),
            };
            Ok(Devices {
                root,
                luks_part: None,
                format_root: true,
                boot,
                format_boot: c.plan.encrypt_luks2,
                format_efi: efi.is_some(),
                efi,
                home: None,
                format_home: false,
                disk,
            })
        }
        TargetMode::ShrinkAndInstallAlong { source_part, efi_part, new_existing_bytes, nfua_alloc_bytes } => {
            let (disk_info, part_info) = c
                .probe
                .partition(&source_part)
                .ok_or_else(|| format!("Partition {source_part} was not found"))?;
            crate::shrink::check_mbr_shrink_eligibility(disk_info, part_info, nfua_alloc_bytes)?;
            let sp = crate::shrink::shrink_plan_exact(part_info, new_existing_bytes, nfua_alloc_bytes)?;
            let disk = disk_info.path.clone();
            let src_num = partition_number(&source_part)
                .ok_or_else(|| format!("Cannot determine partition number of {source_part}"))?;
            let new_mib = sp.new_existing_bytes / crate::shrink::MIB;
            let nfua_mib = sp.nfua_alloc_bytes / crate::shrink::MIB;
            let is_gpt = disk_info.pttype == "gpt" || (disk_info.pttype.is_empty() && c.plan.uefi);

            // 1. Validate partition table geometry & run `sfdisk --no-act` BEFORE resizing anything.
            let (before_table, geom) = if c.dry() {
                c.emit(&format!("Validating partition layout on {disk}"), 0.08, None, None);
                c.run("sfdisk", &["-J", &disk])?;
                c.run("sfdisk", &["--no-act", "--no-reread", &disk])?;
                let secs = crate::shrink::MIB / 512;
                let g = crate::shrink::ShrinkSfdiskGeom {
                    sectorsize: 512,
                    new_existing_sectors: new_mib * secs,
                    new_start_sector: 2048 + new_mib * secs,
                    create_sectors: nfua_mib * secs,
                    create_mib: nfua_mib,
                    is_gpt,
                };
                (None, g)
            } else {
                c.emit(&format!("Validating partition layout on {disk}"), 0.08, None, None);
                let before_json = c.run("sfdisk", &["-J", &disk])?;
                let before_table = crate::shrink::parse_sfdisk_json(&before_json)?;
                let dump = c.run("sfdisk", &["-d", &disk])?;
                let geom = crate::shrink::compute_shrink_sfdisk_geom(
                    &before_table,
                    &source_part,
                    sp.new_existing_bytes,
                    sp.nfua_alloc_bytes,
                )?;
                let noact_script = crate::shrink::build_sfdisk_noact_script(&dump, &source_part, &geom)?;
                let noact_out = c.ex.run("sfdisk", &["--no-act", "--no-reread", &disk], Some(&noact_script))?;
                crate::shrink::verify_sfdisk_noact_output(&noact_out, before_table.partitions.len())?;
                (Some(before_table), geom)
            };

            // 2. Filesystem readiness checks (NTFS hibernation/Fast Startup/dirty OR ext4 fsck) + shrink.
            match sp.fs_type {
                crate::shrink::ShrinkFs::Ntfs => {
                    let size_arg = format!("{new_mib}Mi");
                    c.emit(&format!("Checking {source_part} before shrinking"), 0.15, None, None);
                    if let Err(e) = c.run("ntfsinfo", &["-m", &source_part]) {
                        return Err(format!(
                            "NTFS volume {source_part} is dirty or hibernated (Windows Fast Startup): boot Windows, disable Fast Startup ('powercfg /h off'), run 'chkdsk /f', and shut down completely before shrinking ({e})"
                        ));
                    }
                    if let Err(e) = c.run("ntfsresize", &["--no-action", "--no-progress-bar", "--size", &size_arg, &source_part]) {
                        return Err(format!(
                            "NTFS volume {source_part} failed shrink pre-check (if Windows Fast Startup/hibernation or unclean journal is reported, run 'chkdsk /f' and disable Fast Startup first): {e}"
                        ));
                    }
                    c.emit(&format!("Shrinking NTFS filesystem on {source_part}"), 0.35, None, None);
                    c.run("ntfsresize", &["--force", "--size", &size_arg, &source_part])?;
                }
                crate::shrink::ShrinkFs::Ext4 => {
                    let size_arg = format!("{new_mib}M");
                    c.emit(&format!("Checking ext4 filesystem on {source_part}"), 0.15, None, None);
                    // e2fsck exits 0 (clean) or 1 (filesystem errors corrected); >= 2 is non-recoverable without intervention.
                    let (code, _) = c.ex.run_allow_codes("e2fsck", &["-f", "-p", &source_part], None, &[0, 1])?;
                    if code == 1 {
                        c.report.log.push(format!("e2fsck -f -p corrected filesystem errors on {source_part} (exit 1)"));
                    }
                    c.emit(&format!("Shrinking ext4 filesystem on {source_part}"), 0.35, None, None);
                    c.run("resize2fs", &[&source_part, &size_arg])?;
                }
            }

            // 3. Shrink partition boundary and append new partition at explicit 1 MiB-aligned `start=<sector>`.
            c.emit(&format!("Shrinking partition {source_part} on {disk}"), 0.6, None, None);
            let src_num_s = src_num.to_string();
            let shrink_script = format!("size={}\n", geom.new_existing_sectors);
            c.ex.run("sfdisk", &["--no-reread", "-N", &src_num_s, &disk], Some(&shrink_script))?;
            c.run("partprobe", &[&disk]).ok();
            c.run("udevadm", &["settle", "--timeout=30"])?;

            c.emit(&format!("Creating NFUA OS partition on {disk}"), 0.8, None, None);
            let add_script = if geom.is_gpt {
                format!(
                    "start={}, size={}, type={}, name=\"NFUA OS\"\n",
                    geom.new_start_sector,
                    geom.create_sectors,
                    LINUX_PARTTYPE.to_ascii_uppercase()
                )
            } else {
                format!(
                    "start={}, size={}, type=83\n",
                    geom.new_start_sector,
                    geom.create_sectors
                )
            };
            c.ex.run("sfdisk", &["--no-reread", "--append", &disk], Some(&add_script))?;
            c.report.log.push(format!("shrink & create on {disk}:\n{shrink_script}{add_script}"));
            c.run("partprobe", &[&disk]).ok();
            c.run("udevadm", &["settle", "--timeout=30"])?;

            let root = if c.dry() {
                partition_path(&disk, crate::shrink::next_unused_part_num(disk_info))
            } else {
                let before_tbl = before_table.as_ref().ok_or_else(|| "Missing pre-shrink sfdisk table".to_string())?;
                let after_json = c.run("sfdisk", &["-J", &disk])?;
                let after_tbl = crate::shrink::parse_sfdisk_json(&after_json)?;
                crate::shrink::find_new_sfdisk_partition(before_tbl, &after_tbl, geom.new_start_sector)
                    .ok_or_else(|| format!("Could not find newly created NFUA OS partition in sfdisk -J output for {disk}"))?
            };
            Ok(Devices {
                root,
                luks_part: None,
                format_root: true,
                boot: None,
                format_boot: false,
                efi: efi_part.filter(|_| c.plan.uefi),
                format_efi: false,
                home: None,
                format_home: false,
                disk,
            })
        }
        TargetMode::ReplacePartition { root_part, efi_part } => {
            c.emit("Keeping the partition table as it is", 1.0, None, None);
            let disk = crate::probe::disk_of_partition(&root_part).unwrap_or_default();
            Ok(Devices { root: root_part, luks_part: None, format_root: true, boot: None, format_boot: false, efi: efi_part.filter(|_| c.plan.uefi), format_efi: false, home: None, format_home: false, disk })
        }
        TargetMode::Manual { root_part, format_root, efi_part, format_efi, home_part, format_home } => {
            c.emit("Keeping the partition table as it is", 1.0, None, None);
            let disk = crate::probe::disk_of_partition(&root_part).unwrap_or_default();
            Ok(Devices { root: root_part, luks_part: None, format_root, boot: None, format_boot: false, efi: efi_part.filter(|_| c.plan.uefi), format_efi, home: home_part, format_home, disk })
        }
    }
}

fn mkfs(c: &mut Ctx, fs: RootFs, dev: &str) -> Result<(), String> {
    match fs {
        RootFs::Btrfs => c.run("mkfs.btrfs", &["-f", "-L", "NFUA OS", dev]).map(|_| ()),
        RootFs::Ext4 => c.run("mkfs.ext4", &["-F", "-q", "-L", "NFUA OS", dev]).map(|_| ()),
    }
}

fn format(c: &mut Ctx, g: &mut MountGuard, d: &mut Devices) -> Result<(), String> {
    c.stage(2, "Formatting");
    let fs = c.plan.root_fs;
    if let (Some(e), true) = (&d.efi, d.format_efi) {
        c.emit(&format!("Formatting {e} as FAT32 (EFI)"), 0.1, None, None);
        c.run("mkfs.vfat", &["-F", "32", "-n", "EFI", e])?;
    }
    if let (Some(b), true) = (&d.boot, d.format_boot) {
        c.emit(&format!("Formatting {b} as ext4 (/boot)"), 0.2, None, None);
        c.run("mkfs.ext4", &["-F", "-q", "-L", "NFUA BOOT", b])?;
    }
    if d.format_root {
        if c.plan.encrypt_luks2 {
            let raw = d.root.clone();
            c.emit(&format!("Encrypting {raw} with LUKS2"), 0.25, None, None);
            c.ex.run(
                "cryptsetup",
                &[
                    "luksFormat",
                    "--type",
                    "luks2",
                    "--cipher",
                    "aes-xts-plain64",
                    "--key-size",
                    "512",
                    "--hash",
                    "sha512",
                    "--pbkdf",
                    "argon2id",
                    "--batch-mode",
                    "--key-file",
                    "-",
                    &raw,
                ],
                Some(&c.plan.luks_passphrase),
            )?;
            c.emit("Opening encrypted volume", 0.35, None, None);
            c.ex.run(
                "cryptsetup",
                &["open", "--key-file", "-", &raw, pi::CRYPT_MAPPER_NAME],
                Some(&c.plan.luks_passphrase),
            )?;
            g.track_luks(pi::CRYPT_MAPPER_NAME);
            d.luks_part = Some(raw);
            d.root = format!("/dev/mapper/{}", pi::CRYPT_MAPPER_NAME);
        }
        c.emit(&format!("Formatting {} as {}", d.root, fs.as_str()), 0.5, None, None);
        mkfs(c, fs, &d.root)?;
    }
    if let (Some(h), true) = (&d.home, d.format_home) {
        c.emit(&format!("Formatting {h} as {}", fs.as_str()), 0.8, None, None);
        mkfs(c, fs, h)?;
    }
    c.run("udevadm", &["settle", "--timeout=30"])?;
    Ok(())
}

/// Root is btrfs laid out with our subvolumes (formatted now as btrfs).
fn uses_subvols(c: &Ctx, d: &Devices) -> bool {
    d.format_root && c.plan.root_fs == RootFs::Btrfs
}

fn root_fstype(c: &mut Ctx, d: &Devices) -> Result<String, String> {
    if d.format_root {
        return Ok(c.plan.root_fs.as_str().into());
    }
    match c.probe.partition(&d.root) {
        Some((_, p)) if !p.fstype.is_empty() => Ok(p.fstype.clone()),
        _ => c.blkid("TYPE", &d.root),
    }
}

/// Verify a freshly mounted root filesystem is empty (except optional `lost+found`).
pub fn check_root_mount_empty(dir: &Path) -> Result<(), String> {
    let rd = std::fs::read_dir(dir).map_err(|e| format!("read root mount {}: {e}", dir.display()))?;
    for entry in rd {
        let entry = entry.map_err(|e| format!("read root mount entry in {}: {e}", dir.display()))?;
        let name = entry.file_name();
        if name != "lost+found" {
            return Err(format!(
                "Refusing install onto non-empty root filesystem at {} (found {})",
                dir.display(),
                name.to_string_lossy()
            ));
        }
    }
    Ok(())
}

fn mount_target(c: &mut Ctx, g: &mut MountGuard, d: &Devices) -> Result<(), String> {
    c.stage(3, "Mounting the new system");
    let target = c.target.clone();
    if !c.dry() && target.exists() && std::fs::read_dir(&target).map(|mut r| r.next().is_some()).unwrap_or(false) {
        return Err(format!("{} is not empty (left mounted by an earlier run?)", target.display()));
    }
    if uses_subvols(c, d) {
        let top = if c.dry() {
            PathBuf::from(format!("{}-top", target.display()))
        } else {
            create_private_temp_dir(&format!("{}-top-", target.display()))?
        };
        g.mount(c.ex, &["-t", "btrfs", "-o", "subvolid=5"], &d.root, &top)?;
        if !c.dry() {
            check_root_mount_empty(&top)?;
        }
        for (sv, _) in pi::BTRFS_SUBVOLS {
            if *sv == "@home" && d.home.is_some() {
                continue;
            }
            let p = top.join(sv).to_string_lossy().to_string();
            c.run("btrfs", &["subvolume", "create", &p])?;
        }
        g.unmount_from(&top, c.ex)?;
        if !c.dry() {
            let _ = std::fs::remove_dir(&top);
        }
        for (sv, mp) in pi::BTRFS_SUBVOLS {
            if *sv == "@home" && d.home.is_some() {
                continue;
            }
            let opts = format!("{},subvol={sv}", pi::BTRFS_OPTS);
            let dst = c.t(mp);
            g.mount(c.ex, &["-t", "btrfs", "-o", &opts], &d.root, &dst)?;
        }
    } else {
        let fstype = root_fstype(c, d)?;
        g.mount(c.ex, &["-t", &fstype, "-o", "noatime"], &d.root, &target)?;
        if !c.dry() {
            check_root_mount_empty(&target)?;
        }
    }
    if let Some(h) = &d.home {
        let dst = c.t("/home");
        g.mount(c.ex, &["-o", "noatime"], h, &dst)?;
    }
    if let Some(b) = &d.boot {
        let dst = c.t("/boot");
        g.mount(c.ex, &["-t", "ext4", "-o", "defaults"], b, &dst)?;
    }
    if let Some(e) = &d.efi {
        let dst = c.t("/boot/efi");
        g.mount(c.ex, &["-t", "vfat", "-o", "umask=0077"], e, &dst)?;
    }
    c.emit("Mounted", 1.0, None, None);
    Ok(())
}

/// Case-insensitive child lookup (FAT keeps the case it was given: `EFI/Boot`).
fn ci_child(dir: &Path, name: &str) -> Option<PathBuf> {
    std::fs::read_dir(dir).ok()?.flatten().map(|e| e.path()).find(|p| {
        p.file_name().and_then(|n| n.to_str()).is_some_and(|n| n.eq_ignore_ascii_case(name))
    })
}

fn copy_dir(src: &Path, dst: &Path) -> std::io::Result<()> {
    std::fs::create_dir_all(dst)?;
    for e in std::fs::read_dir(src)?.flatten() {
        let p = e.path();
        let to = dst.join(e.file_name());
        if e.file_type()?.is_dir() {
            copy_dir(&p, &to)?;
        } else {
            std::fs::copy(&p, &to)?;
        }
    }
    Ok(())
}

/// Another system's `EFI/ubuntu` on the chosen ESP: warn (or stop when the plan says so) and keep
/// a copy of the folder on the new system.
fn esp_check(c: &mut Ctx, d: &Devices) -> Result<(), String> {
    c.stage(4, "Looking at the EFI partition");
    if c.uses_steps() {
        // the live side's check: warns in a window, exits non-zero when the user stops
        return c.install_step("espcheck", 0.1).map_err(|e| format!("Installation stopped at the EFI partition check: {e}"));
    }
    if !c.plan.uefi || c.dry() || d.format_efi {
        c.emit("Nothing to check", 1.0, None, None);
        return Ok(());
    }
    let esp = c.t("/boot/efi");
    let Some(ub) = ci_child(&esp, "EFI").and_then(|e| ci_child(&e, pi::EFI_BOOTLOADER_ID)) else {
        c.emit("The EFI partition holds no other system's boot folder", 1.0, None, None);
        return Ok(());
    };
    let Some(owner) = detect_shared_esp_owner(c, &esp, Some(&d.root)) else {
        c.emit("The EFI boot folder belongs to no other installed system: NFUA OS uses it", 1.0, None, None);
        return Ok(());
    };
    if !c.plan.continue_on_shared_esp {
        return Err(format!(
            "Installation stopped: the EFI partition is shared with another system's EFI/ubuntu boot folder (on {owner}). \
             Nothing was written to it. Install again with an EFI partition of its own."
        ));
    }
    c.note(&format!(
        "warning: the EFI partition holds another system's EFI/ubuntu boot folder (on {owner}); that system will start \
         through NFUA OS's boot menu. A copy is kept in /var/backups/nfua-install/EFI-ubuntu-before-install"
    ));
    let bak = c.t(&format!("/var/backups/nfua-install/EFI-{}-before-install", pi::EFI_BOOTLOADER_ID));
    if let Err(e) = copy_dir(&ub, &bak) {
        c.note(&format!("warning: could not copy the other system's EFI/ubuntu: {e}"));
    }
    Ok(())
}

fn copy_system(c: &mut Ctx) -> Result<(), String> {
    c.stage(5, "Copying the system");
    let sq = c.plan.squashfs_path.to_string_lossy().to_string();
    let target = c.target.to_string_lossy().to_string();
    let total = if c.probe.squashfs_unpacked_bytes > 0 { c.probe.squashfs_unpacked_bytes } else { c.probe.squashfs_bytes * 3 };
    let start = Instant::now();
    let mut last = -1.0f32;
    let tx = c.tx.clone();
    let base = c.base_percent();
    let share = STAGES[5].1;
    let simulated = c.dry();
    let mut on_line = |l: &str| {
        let Some(p) = parse_unsquashfs_progress(l) else { return };
        if p <= last {
            return;
        }
        last = p;
        let (speed, eta) = if simulated {
            // a dry run shows what the bar looks like at a typical USB 3 speed
            const SIM_MBS: f32 = 180.0;
            (Some(SIM_MBS), Some((total as f32 * (100.0 - p) / 100.0 / (SIM_MBS * 1_000_000.0)).round() as u32))
        } else {
            copy_rate(total, p, start.elapsed())
        };
        let _ = tx.send(ProgressEvent {
            step_idx: 5,
            step_count: STAGES.len(),
            stage: STAGES[5].0.into(),
            detail: format!("Copying system files: {p:.0}%"),
            percent: base + share * p / 100.0,
            speed_mbs: speed,
            eta_secs: eta,
            done: false,
            error: None,
        });
    };
    c.ex.run_lines("unsquashfs", &["-f", "-percentage", "-d", &target, &sq], &mut on_line)?;
    c.report.log.push(format!("system copied from {sq} in {:.0} s", start.elapsed().as_secs_f32()));
    Ok(())
}

fn mount_chroot_fs(c: &mut Ctx, g: &mut MountGuard) -> Result<(), String> {
    let binds: &[(&[&str], &str, &str)] = &[
        (&["-t", "proc"], "proc", "/proc"),
        (&["-t", "sysfs"], "sys", "/sys"),
        (&["--bind"], "/dev", "/dev"),
        (&["--bind"], "/dev/pts", "/dev/pts"),
        (&["-t", "tmpfs"], "tmpfs", "/run"),
        (&["--bind"], "/run/udev", "/run/udev"),
    ];
    for (args, src, dst) in binds {
        let to = c.t(dst);
        g.mount(c.ex, args, src, &to)?;
    }
    if c.plan.uefi {
        let to = c.t("/sys/firmware/efi/efivars");
        g.mount(c.ex, &["-t", "efivarfs"], "efivarfs", &to)?;
    }
    Ok(())
}

fn probe_has_other_os(c: &Ctx) -> bool {
    if matches!(c.plan.mode, TargetMode::ShrinkAndInstallAlong { .. }) {
        return true;
    }
    for d in c.probe.target_disks() {
        if let TargetMode::EraseDisk { disk } = &c.plan.mode {
            if d.path == *disk {
                continue;
            }
        }
        for p in &d.partitions {
            let skip = match &c.plan.mode {
                TargetMode::ReplacePartition { root_part, .. } => p.path == *root_part,
                TargetMode::Manual { root_part, format_root: true, .. } => p.path == *root_part,
                _ => false,
            };
            if skip || p.is_esp {
                continue;
            }
            if let Some(hint) = &p.os_hint {
                if !matches!(
                    hint.as_str(),
                    "" | "EFI system" | "Reserved (other system)" | "BIOS boot" | "Linux swap" | "exFAT data" | "FAT data"
                ) {
                    return true;
                }
            }
        }
    }
    false
}

fn configure(c: &mut Ctx, d: &Devices) -> Result<(), String> {
    c.stage(6, "Writing the system configuration");
    // machine id (systemd + D-Bus link), as the shipped installer
    let t = c.target.to_string_lossy().to_string();
    if !c.dry() {
        let _ = std::fs::remove_file(c.t("/etc/machine-id"));
    }
    c.run("systemd-machine-id-setup", &[&format!("--root={t}")])?;
    if !c.dry() {
        let link = c.t("/var/lib/dbus/machine-id");
        let _ = std::fs::create_dir_all(link.parent().unwrap_or(Path::new("/")));
        let _ = std::fs::remove_file(&link);
        std::os::unix::fs::symlink("/etc/machine-id", &link).map_err(|e| format!("dbus machine-id: {e}"))?;
    }
    c.emit("File systems, language, time zone, keyboard, sign-in", 0.2, None, None);
    let root_uuid = c.blkid("UUID", &d.root)?;
    let boot_uuid = match &d.boot {
        Some(b) => Some(c.blkid("UUID", b)?),
        None => None,
    };
    let efi_uuid = match &d.efi {
        Some(e) => Some(c.blkid("UUID", e)?),
        None => None,
    };
    let home = match &d.home {
        Some(h) => {
            let fstype = if d.format_home { c.plan.root_fs.as_str().to_string() } else { c.blkid("TYPE", h)? };
            Some((c.blkid("UUID", h)?, fstype))
        }
        None => None,
    };
    let luks_uuid = match &d.luks_part {
        Some(lp) => Some(c.blkid("UUID", lp)?),
        None => None,
    };
    let os_prober_entries = if !c.dry() && !c.uses_steps() {
        crate::probe::parse_os_prober(&c.run("os-prober", &[]).unwrap_or_default())
    } else {
        Vec::new()
    };
    let dual_boot = !os_prober_entries.is_empty() || probe_has_other_os(c);
    let fstab = FstabSpec { root_uuid, root_fstype: root_fstype(c, d)?, btrfs_subvols: uses_subvols(c, d), boot_uuid, efi_uuid, home };
    let greeter = if c.dry() { pi::GREETER.to_string() } else { pi::pick_greeter(&c.target) };
    let inp = ConfigInputs { plan: c.plan, fstab, greeter, luks_uuid, dual_boot };
    if c.dry() {
        for f in [
            "/etc/fstab", "/etc/hostname", "/etc/hosts", "/etc/default/locale", "/etc/locale.gen", "/etc/timezone", "/etc/localtime",
            "/etc/default/keyboard", "/etc/X11/xorg.conf.d/00-keyboard.conf", "/etc/lightdm/lightdm.conf", "/etc/sudoers.d/10-installer",
            "/etc/default/grub", "/etc/skel/.config/nfua/locale.json",
        ] {
            c.report.files.push(f.into());
        }
        if let Some(lu) = &inp.luks_uuid {
            c.report.files.push("/etc/crypttab".into());
            c.report.files.push("/etc/initramfs-tools/initramfs.conf".into());
            if inp.fstab.boot_uuid.is_none() {
                c.report.files.push("/etc/default/grub.d/60-nfua-luks.cfg".into());
            }
            c.report.log.push(format!("crypttab:\n{}", pi::crypttab(pi::CRYPT_MAPPER_NAME, lu)));
            c.report.log.push("initramfs.conf: KEYMAP=y".into());
        }
        if inp.dual_boot {
            c.report.log.push("grub: dual-boot menu enabled (GRUB_TIMEOUT_STYLE=menu, GRUB_TIMEOUT=5)".into());
        }
        c.report.log.push(format!("fstab:\n{}", pi::fstab(&inp.fstab)));
    } else {
        let files = pi::write_config_tree(&c.target, &inp)?;
        c.report.files.extend(files);
    }
    c.emit("Generating locales", 0.5, None, None);
    c.chroot(&["locale-gen"], None)?;
    // network connections made in the live session (Wi-Fi joined while installing)
    copy_network_connections(c);
    // hardware clock (UTC), then local time when another system keeps it so
    c.emit("Setting the hardware clock", 0.8, None, None);
    if let Err(e) = c.run("hwclock", &["--systohc", "--utc"]) {
        c.note(&format!("warning: the hardware clock could not be written: {e}"));
    }
    clock(c, &os_prober_entries)?;
    if c.dry() && !c.uses_steps() {
        c.report.files.push("/var/lib/nfua-install/clock.record".into());
    }
    Ok(())
}

fn copy_network_connections(c: &mut Ctx) {
    use std::os::unix::fs::{DirBuilderExt as _, OpenOptionsExt as _, PermissionsExt as _};
    const MAX_CONN_BYTES: u64 = 1024 * 1024;
    let src = Path::new("/etc/NetworkManager/system-connections");
    if c.dry() {
        return;
    }
    if std::fs::symlink_metadata(src).map_or(true, |m| m.file_type().is_symlink() || !m.is_dir()) {
        return;
    }
    let dst_dir = c.t("/etc/NetworkManager/system-connections");
    match std::fs::symlink_metadata(&dst_dir) {
        Ok(m) if m.file_type().is_symlink() || !m.is_dir() => return,
        Ok(_) => {
            let _ = std::fs::set_permissions(&dst_dir, std::fs::Permissions::from_mode(0o700));
        }
        Err(_) => {
            let _ = std::fs::DirBuilder::new().recursive(true).mode(0o700).create(&dst_dir);
            let _ = std::fs::set_permissions(&dst_dir, std::fs::Permissions::from_mode(0o700));
        }
    }
    let Ok(rd) = std::fs::read_dir(src) else { return };
    for e in rd.flatten() {
        let name = e.file_name();
        let Some(name_str) = name.to_str() else { continue };
        if name_str.is_empty() || name_str.starts_with('.') || name_str.contains('/') || name_str.contains('\0') {
            continue;
        }
        let Ok(f) = std::fs::OpenOptions::new()
            .read(true)
            .custom_flags(libc::O_NOFOLLOW | libc::O_NONBLOCK | libc::O_CLOEXEC)
            .open(e.path())
        else {
            continue;
        };
        let Ok(meta) = f.metadata() else { continue };
        if !meta.is_file() || meta.len() > MAX_CONN_BYTES {
            continue;
        }
        let mut data = Vec::new();
        if f.take(MAX_CONN_BYTES + 1).read_to_end(&mut data).is_ok() && data.len() as u64 <= MAX_CONN_BYTES {
            let _ = c.write_file(&format!("/etc/NetworkManager/system-connections/{name_str}"), &data, 0o600);
        }
    }
}

fn clock(c: &mut Ctx, entries: &[crate::probe::OsProberEntry]) -> Result<(), String> {
    if c.uses_steps() {
        return c.install_step("clock", 0.9);
    }
    let found = pi::local_rtc_systems(entries);
    if found.is_empty() {
        c.report.log.push("clock: no other system keeps the hardware clock in local time: UTC".into());
        return c.write_file("/var/lib/nfua-install/clock.record", b"rtc utc\n", 0o644);
    }
    let adj = pi::adjtime_local(c.read_target("/etc/adjtime").as_deref());
    c.write_file("/etc/adjtime", adj.as_bytes(), 0o644)?;
    c.note(&format!("clock: {} keeps the hardware clock in local time: NFUA OS reads it as local time too", found.join(", ")));
    let mut rec = format!("rtc local\nfound {}\n", found.join(", "));
    let synced = c.run("timedatectl", &["show", "-p", "NTPSynchronized", "--value"]).unwrap_or_default();
    if synced.trim() == "yes" && c.run("hwclock", &["--systohc", "--localtime", "--noadjfile"]).is_ok() {
        rec += "hwclock local\n";
    } else {
        rec += "hwclock kept\n";
    }
    c.write_file("/var/lib/nfua-install/clock.record", rec.as_bytes(), 0o644)
}

fn create_user(c: &mut Ctx) -> Result<(), String> {
    c.stage(7, "Creating your account");
    let a = c.plan.account.clone();
    let passwd = c.read_target("/etc/passwd").unwrap_or_default();
    if passwd.lines().any(|l| l.starts_with(&format!("{}:", pi::LIVE_USER))) {
        c.chroot(&["userdel", "--remove", pi::LIVE_USER], None)?;
    }
    let groups_file = c.read_target("/etc/group").unwrap_or_default();
    let have = |g: &str| groups_file.lines().any(|l| l.starts_with(&format!("{g}:")));
    let mut groups: Vec<&str> = pi::USER_GROUPS.to_vec();
    let mut optional: Vec<&str> = pi::USER_GROUPS_OPTIONAL.to_vec();
    if a.autologin {
        optional.push(pi::AUTOLOGIN_GROUP);
    }
    for g in optional {
        if c.dry() || !have(g) {
            c.chroot(&["groupadd", "--force", "--system", g], None)?;
        }
        groups.push(g);
    }
    let gl = groups.join(",");
    let home = format!("/home/{}", a.username);
    if !c.dry() {
        if let Ok(md) = std::fs::symlink_metadata(c.t(&home)) {
            if md.file_type().is_symlink() || !md.is_dir() {
                return Err(format!("Refusing unsafe user home path {home}: symlink or non-directory on target"));
            }
        }
    }
    let home_exists = !c.dry() && c.t(&home).is_dir();
    c.emit(&format!("Adding {}", a.username), 0.3, None, None);
    c.chroot(&["useradd", "--create-home", "--user-group", "--shell", pi::USER_SHELL, "--comment", &a.full_name, "--groups", &gl, &a.username], None)?;
    c.chroot(&["chpasswd"], Some(&format!("{}:{}\n", a.username, a.password)))?;
    if home_exists {
        // a kept home partition: the files become the new account's without following symlinks
        c.chroot(&["chown", "-R", "--no-dereference", &format!("{0}:{0}", a.username), &home], None)?;
    }
    c.emit("Keyboard, display and look for the new account", 0.8, None, None);
    write_user_home_files(c, &home)?;
    c.emit("Account ready", 1.0, None, None);
    Ok(())
}

/// Write `rel` inside `home_abs` using component-by-component `O_NOFOLLOW | O_DIRECTORY` traversal,
/// checking every existing parent/target belongs to `uid` and atomically replacing only regular files.
pub(crate) fn write_user_home_file_safe(home_abs: &Path, rel: &str, data: &[u8], uid: u32, gid: u32) -> Result<(), String> {
    use std::ffi::CString;
    use std::os::fd::{AsRawFd as _, FromRawFd as _, OwnedFd};
    use std::os::unix::ffi::OsStrExt as _;
    use std::os::unix::fs::PermissionsExt as _;

    let parts: Vec<&std::ffi::OsStr> = Path::new(rel)
        .components()
        .map(|comp| match comp {
            std::path::Component::Normal(p) => Ok(p),
            _ => Err(format!("Invalid relative user home path {rel:?}")),
        })
        .collect::<Result<Vec<_>, _>>()?;
    let (leaf, parents) = parts
        .split_last()
        .ok_or_else(|| format!("Empty user home path {rel:?}"))?;

    let c_home = CString::new(home_abs.as_os_str().as_bytes())
        .map_err(|_| format!("Invalid user home path {}", home_abs.display()))?;
    let home_raw = unsafe {
        libc::open(
            c_home.as_ptr(),
            libc::O_RDONLY | libc::O_DIRECTORY | libc::O_NOFOLLOW | libc::O_CLOEXEC,
        )
    };
    if home_raw < 0 {
        return Err(format!("open user home {}: {}", home_abs.display(), std::io::Error::last_os_error()));
    }
    // SAFETY: `home_raw` was just returned by `libc::open`.
    let mut cur = unsafe { OwnedFd::from_raw_fd(home_raw) };
    let mut st: libc::stat = unsafe { std::mem::zeroed() };
    if unsafe { libc::fstat(cur.as_raw_fd(), &mut st) } != 0 {
        return Err(format!("stat user home {}: {}", home_abs.display(), std::io::Error::last_os_error()));
    }
    if st.st_uid != uid {
        return Err(format!(
            "Refusing user home {} owned by uid {} (expected {uid})",
            home_abs.display(),
            st.st_uid
        ));
    }

    for part in parents {
        let c_part = CString::new(part.as_bytes()).map_err(|_| format!("Invalid path component in {rel:?}"))?;
        let flags = libc::O_RDONLY | libc::O_DIRECTORY | libc::O_NOFOLLOW | libc::O_CLOEXEC;
        let sub_raw = unsafe { libc::openat(cur.as_raw_fd(), c_part.as_ptr(), flags) };
        cur = if sub_raw >= 0 {
            // SAFETY: valid fd returned by `openat`.
            let sub = unsafe { OwnedFd::from_raw_fd(sub_raw) };
            let mut sub_st: libc::stat = unsafe { std::mem::zeroed() };
            if unsafe { libc::fstat(sub.as_raw_fd(), &mut sub_st) } != 0 {
                return Err(format!("stat {}: {}", rel, std::io::Error::last_os_error()));
            }
            if sub_st.st_uid != uid {
                return Err(format!(
                    "Refusing directory in kept user home ({rel}) owned by uid {} (expected {uid})",
                    sub_st.st_uid
                ));
            }
            sub
        } else {
            let err = std::io::Error::last_os_error();
            if err.kind() != std::io::ErrorKind::NotFound {
                return Err(format!("Refusing unsafe directory in user home ({rel}): {err}"));
            }
            if unsafe { libc::mkdirat(cur.as_raw_fd(), c_part.as_ptr(), 0o755) } != 0 {
                return Err(format!("mkdir {rel}: {}", std::io::Error::last_os_error()));
            }
            let new_raw = unsafe { libc::openat(cur.as_raw_fd(), c_part.as_ptr(), flags) };
            if new_raw < 0 {
                return Err(format!("open created dir {rel}: {}", std::io::Error::last_os_error()));
            }
            // SAFETY: valid fd returned by `openat`.
            let sub = unsafe { OwnedFd::from_raw_fd(new_raw) };
            if unsafe { libc::fchown(sub.as_raw_fd(), uid, gid) } != 0 {
                return Err(format!("fchown {rel}: {}", std::io::Error::last_os_error()));
            }
            sub
        };
    }

    let c_leaf = CString::new(leaf.as_bytes()).map_err(|_| format!("Invalid leaf name in {rel:?}"))?;
    let mut leaf_st: libc::stat = unsafe { std::mem::zeroed() };
    if unsafe { libc::fstatat(cur.as_raw_fd(), c_leaf.as_ptr(), &mut leaf_st, libc::AT_SYMLINK_NOFOLLOW) } == 0 {
        if (leaf_st.st_mode & libc::S_IFMT) != libc::S_IFREG {
            return Err(format!("Refusing symlink or non-regular target in user home ({rel})"));
        }
        if leaf_st.st_uid != uid {
            return Err(format!(
                "Refusing file in kept user home ({rel}) owned by uid {} (expected {uid})",
                leaf_st.st_uid
            ));
        }
    } else {
        let err = std::io::Error::last_os_error();
        if err.kind() != std::io::ErrorKind::NotFound {
            return Err(format!("fstatat {rel}: {err}"));
        }
    }

    let leaf_str = leaf.to_str().unwrap_or("file");
    let tmp_name = format!(".{leaf_str}.nfua-new.{}.{}", std::process::id(), csprng_u64());
    let c_tmp = CString::new(tmp_name.as_str()).map_err(|_| "Invalid temp filename".to_string())?;
    let tmp_raw = unsafe {
        libc::openat(
            cur.as_raw_fd(),
            c_tmp.as_ptr(),
            libc::O_WRONLY | libc::O_CREAT | libc::O_EXCL | libc::O_NOFOLLOW | libc::O_CLOEXEC,
            0o600,
        )
    };
    if tmp_raw < 0 {
        return Err(format!("create {rel}: {}", std::io::Error::last_os_error()));
    }
    // SAFETY: valid fd returned by `openat`.
    let mut tmp_file = unsafe { std::fs::File::from_raw_fd(tmp_raw) };
    let write_res = (|| -> Result<(), String> {
        use std::os::fd::AsFd as _;
        tmp_file.write_all(data).map_err(|e| format!("write {rel}: {e}"))?;
        tmp_file
            .set_permissions(std::fs::Permissions::from_mode(0o644))
            .map_err(|e| format!("chmod {rel}: {e}"))?;
        if unsafe { libc::fchown(tmp_file.as_fd().as_raw_fd(), uid, gid) } != 0 {
            return Err(format!("fchown {rel}: {}", std::io::Error::last_os_error()));
        }
        tmp_file.sync_all().map_err(|e| format!("sync {rel}: {e}"))?;
        drop(tmp_file);
        if unsafe { libc::renameat(cur.as_raw_fd(), c_tmp.as_ptr(), cur.as_raw_fd(), c_leaf.as_ptr()) } != 0 {
            return Err(format!("rename {rel}: {}", std::io::Error::last_os_error()));
        }
        let _ = unsafe { libc::fsync(cur.as_raw_fd()) };
        Ok(())
    })();
    if write_res.is_err() {
        unsafe {
            libc::unlinkat(cur.as_raw_fd(), c_tmp.as_ptr(), 0);
        }
    }
    write_res
}

/// The session keyboard and the wizard's look / display choices, in the new user's home, owned
/// by the new user (every folder made on the way too).
fn write_user_home_files(c: &mut Ctx, home: &str) -> Result<(), String> {
    let files = pi::user_home_files(c.plan);
    if c.dry() {
        c.report.files.extend(files.iter().map(|(rel, _)| format!("{home}/{rel}")));
        return Ok(());
    }
    let passwd = c.read_target("/etc/passwd").unwrap_or_default();
    let (uid, gid) = pi::passwd_ids(&passwd, &c.plan.account.username)
        .ok_or_else(|| format!("{} is not in the new system's /etc/passwd", c.plan.account.username))?;
    let home_abs = c.t(home);
    for (rel, data) in files {
        write_user_home_file_safe(&home_abs, &rel, data.as_bytes(), uid, gid)?;
        c.report.files.push(format!("{home}/{rel}"));
    }
    Ok(())
}

fn remove_live(c: &mut Ctx) -> Result<(), String> {
    c.stage(8, "Removing the live session's packages");
    if c.uses_steps() {
        if !c.plan.uefi {
            c.install_step("bootpkg", 0.05)?;
        }
        c.install_step("removelive", 0.3)?;
        return c.install_step("gpudriver", 0.8);
    }
    let status = c.read_target("/var/lib/dpkg/status").unwrap_or_default();
    let installed = pi::parse_dpkg_installed(&status);
    let share = Path::new(pi::LIVE_SHARE);
    let list = std::fs::read_to_string(share.join("remove-packages.list")).ok();
    if list.is_none() {
        c.report.log.push("removelive: no remove-packages.list on the live medium: fallback list".into());
    }
    let pkgs = if c.dry() {
        // a dry run cannot read the target's dpkg status: show the list as it would be
        let all: std::collections::HashSet<String> = list.as_deref().map(pi::parse_package_list).unwrap_or_else(|| {
            pi::FALLBACK_LIVE_PACKAGES.iter().map(|s| s.to_string()).collect()
        }).into_iter().chain(pi::ALWAYS_REMOVE.iter().map(|s| s.to_string())).collect();
        pi::live_removal_packages(list.as_deref(), &all)
    } else {
        pi::live_removal_packages(list.as_deref(), &installed)
    };
    if !pkgs.is_empty() {
        let mut args = vec!["apt-get", "purge", "-y", "--no-download"];
        args.extend(pkgs.iter().map(String::as_str));
        c.chroot(&args, None)?;
    }
    let files = pi::live_removal_files(std::fs::read_to_string(share.join("remove-files.list")).ok().as_deref());
    for f in files {
        c.report.commands_note(&format!("rm -rf {}{f}", c.target.display()));
        if !c.dry() {
            let p = c.t(&f);
            let _ = if p.is_dir() { std::fs::remove_dir_all(&p) } else { std::fs::remove_file(&p) };
        }
    }
    c.emit("Choosing the graphics driver", 0.6, None, None);
    gpu_driver(c, &installed, share)
}

fn install_language_extras(c: &mut Ctx) -> Result<(), String> {
    if !c.plan.install_lang_extras {
        return Ok(());
    }
    let Some(pack) = crate::system::language_extra_pack(&c.plan.locale_code) else {
        return Ok(());
    };
    if !c.probe.online {
        c.note(&format!(
            "language extras: offline — skipping {} (installable later in Settings -> Language)",
            pack.title
        ));
        return Ok(());
    }
    c.emit(&format!("Installing {}", pack.title), 0.85, None, None);
    if !c.dry() {
        // Ensure DNS works inside chroot while /run is a fresh tmpfs
        if let Ok(dns) = std::fs::read("/etc/resolv.conf") {
            let stub = c.t("/run/systemd/resolve/stub-resolv.conf");
            if let Some(parent) = stub.parent() {
                let _ = std::fs::create_dir_all(parent);
            }
            let _ = std::fs::write(&stub, dns);
        }
    }
    if let Err(e) = c.chroot(&["apt-get", "update"], None) {
        c.note(&format!("warning: language extras apt-get update failed: {e}"));
        return Ok(());
    }
    let mut args = vec!["apt-get", "install", "-y"];
    args.extend_from_slice(pack.apt_packages);
    if let Err(e) = c.chroot(&args, None) {
        c.note(&format!(
            "warning: could not install {} ({e}); installable later in Settings -> Language",
            pack.title
        ));
        return Ok(());
    }
    if let Some(env_body) = pi::ime_environment_conf_for_plan(c.plan) {
        let name = crate::system::IME_DROPIN_FILENAME;
        c.write_file(&format!("/etc/environment.d/{name}"), env_body.as_bytes(), 0o644)?;
        c.write_file(&format!("/etc/skel/.config/environment.d/{name}"), env_body.as_bytes(), 0o644)?;
        let home_rel = format!("/home/{}", c.plan.account.username);
        let rel = format!(".config/environment.d/{name}");
        if c.dry() {
            c.report.files.push(format!("{home_rel}/{rel}"));
        } else {
            let passwd = c.read_target("/etc/passwd").unwrap_or_default();
            let (uid, gid) = pi::passwd_ids(&passwd, &c.plan.account.username)
                .ok_or_else(|| format!("{} is not in the new system's /etc/passwd", c.plan.account.username))?;
            write_user_home_file_safe(&c.t(&home_rel), &rel, env_body.as_bytes(), uid, gid)?;
            c.report.files.push(format!("{home_rel}/{rel}"));
        }
        c.report.log.push(format!("language extras IME env:\n{env_body}"));
    }
    c.report.log.push(format!("language extras installed: {}", pack.apt_packages.join(" ")));
    Ok(())
}

impl RunReport {
    fn commands_note(&mut self, s: &str) {
        self.log.push(s.to_string());
    }
}

fn read_pci_displays() -> Vec<pi::PciDisplay> {
    let mut out = Vec::new();
    let Ok(rd) = std::fs::read_dir("/sys/bus/pci/devices") else { return out };
    for e in rd.flatten() {
        let p = e.path();
        let r = |n: &str| std::fs::read_to_string(p.join(n)).unwrap_or_default().trim().to_string();
        let class = r("class");
        if !class.starts_with("0x03") {
            continue;
        }
        out.push(pi::PciDisplay {
            slot: e.file_name().to_string_lossy().into(),
            vendor: r("vendor"),
            class,
            driver: std::fs::read_link(p.join("driver")).ok().and_then(|l| l.file_name().map(|n| n.to_string_lossy().into_owned())),
            modalias: r("modalias"),
        });
    }
    out
}

fn gpu_driver(c: &mut Ctx, installed: &std::collections::HashSet<String>, share: &Path) -> Result<(), String> {
    let list = std::fs::read_to_string(share.join("remove-nvidia.list")).ok().filter(|s| !s.trim().is_empty());
    let status = c.read_target("/var/lib/dpkg/status").unwrap_or_default();
    let proc_gpus = std::fs::read_dir("/proc/driver/nvidia/gpus").map(|mut r| r.next().is_some()).unwrap_or(false);
    let cmd = std::fs::read_to_string("/proc/cmdline").unwrap_or_default();
    let decision = pi::gpu_driver_decision(list.is_some(), &read_pci_displays(), proc_gpus, &cmd, &pi::nvidia_modaliases(&status));
    match decision {
        GpuDriverDecision::NoDriverImage => {
            c.report.log.push("graphics driver: this image carries no NVIDIA driver: nothing to remove".into());
            Ok(())
        }
        GpuDriverDecision::Keep { reason } => {
            c.note(&format!("graphics driver: NVIDIA driver kept ({reason})"));
            c.write_file("/var/lib/nfua-install/gpu-driver.record", format!("decision keep\nreason {reason}\n").as_bytes(), 0o644)
        }
        GpuDriverDecision::Remove { reason } => {
            c.note(&format!("graphics driver: removing the NVIDIA driver ({reason})"));
            let pkgs: Vec<String> = pi::parse_package_list(list.as_deref().unwrap_or("")).into_iter().filter(|p| installed.contains(p) || c.dry()).collect();
            let mut rec = format!("decision remove\nreason {reason}\n");
            let mut purged = true;
            if !pkgs.is_empty() {
                let mut args = vec!["apt-get", "purge", "-y", "--no-download"];
                args.extend(pkgs.iter().map(String::as_str));
                if let Err(e) = c.chroot(&args, None) {
                    purged = false;
                    c.note(&format!("warning: graphics driver: the purge failed, NVIDIA packages left in place: {e}"));
                    rec += "leftovers kept: the purge failed\n";
                }
            }
            if purged && !c.dry() {
                for rel in nvidia_leftovers(&c.target) {
                    let from = c.t(&rel);
                    let to = c.t(&format!("/var/backups/nfua-install/nvidia-leftovers{rel}"));
                    let _ = std::fs::create_dir_all(to.parent().unwrap_or(Path::new("/")));
                    if std::fs::rename(&from, &to).is_ok() {
                        rec += &format!("moved {rel}\n");
                    }
                }
            }
            c.write_file("/var/lib/nfua-install/gpu-driver.record", rec.as_bytes(), 0o644)
        }
    }
}

/// NVIDIA files no installed package owns (relative to `root`, with a leading `/`).
fn nvidia_leftovers(root: &Path) -> Vec<String> {
    let mut owned = std::collections::HashSet::new();
    if let Ok(rd) = std::fs::read_dir(root.join("var/lib/dpkg/info")) {
        for e in rd.flatten() {
            if e.path().extension().is_some_and(|x| x == "list") {
                for l in std::fs::read_to_string(e.path()).unwrap_or_default().lines() {
                    owned.insert(l.to_string());
                }
            }
        }
    }
    let usr_merge = |rel: &str| -> String {
        for pre in ["/usr/lib/", "/usr/bin/", "/usr/sbin/"] {
            if let Some(rest) = rel.strip_prefix(pre) {
                return format!("/{}/{rest}", &pre[5..pre.len() - 1]);
            }
        }
        rel.to_string()
    };
    let mut out = Vec::new();
    let mut consider = |rel: String| {
        if !owned.contains(&rel) && !owned.contains(&usr_merge(&rel)) {
            out.push(rel);
        }
    };
    for dir in pi::NVIDIA_LEFTOVER_DIRS {
        if let Ok(rd) = std::fs::read_dir(root.join(dir)) {
            for e in rd.flatten() {
                let n = e.file_name().to_string_lossy().to_string();
                if n.contains("nvidia") {
                    consider(format!("/{dir}/{n}"));
                }
            }
        }
    }
    for dir in ["etc/systemd/system", "usr/lib/systemd/system", "usr/bin"] {
        if let Ok(rd) = std::fs::read_dir(root.join(dir)) {
            for e in rd.flatten() {
                let n = e.file_name().to_string_lossy().to_string();
                if n.starts_with("nvidia") || (dir == "usr/bin" && n == "prime-select") {
                    consider(format!("/{dir}/{n}"));
                }
            }
        }
    }
    if root.join("etc/prime-discrete").exists() {
        consider("/etc/prime-discrete".into());
    }
    out.sort();
    out
}

fn hardware_defaults(c: &mut Ctx) -> Result<(), String> {
    c.stage(9, "Applying the hardware defaults");
    if c.uses_steps() {
        return c.install_step("defaults", 0.1);
    }
    let bin = "/usr/bin/nfua-hwsetup";
    let ram = (c.probe.ram_gb * 1024.0 * 1024.0 * 1024.0) as u64;
    let t = c.target.to_string_lossy().to_string();
    let ram_s = ram.to_string();
    let mut args = vec!["--distro", "--target", t.as_str()];
    if ram > 0 {
        args.extend(["--ram-bytes", ram_s.as_str()]);
    }
    let posix_locale = pi::target_posix_locale(c.plan);
    args.extend(["--locale", posix_locale.as_str(), "--timezone", c.plan.region.timezone.as_str()]);
    if c.dry() || Path::new(bin).exists() {
        let args_owned: Vec<String> = args.iter().map(|s| s.to_string()).collect();
        let refs: Vec<&str> = args_owned.iter().map(String::as_str).collect();
        match c.ex.run(bin, &refs, None) {
            Ok(_) => c.report.log.push(format!("hardware defaults written ({})", cmdline(bin, &refs))),
            Err(e) => c.note(&format!("warning: hardware defaults NOT written (the base defaults stay): {e}")),
        }
    } else {
        c.note("warning: hardware defaults NOT written: nfua-hwsetup is missing (the base defaults stay)");
    }
    if !c.dry() {
        let _ = std::fs::remove_file(c.t(pi::INITRAMFS_MODULES_DROPIN));
    }
    c.report.log.push("initramfs: MODULES=most kept (broad storage/USB controller coverage)".into());
    Ok(())
}

/// The ISO's `pool/` (BIOS GRUB packages), next to the squashfs folder.
fn iso_pool(squashfs: &Path) -> PathBuf {
    squashfs.parent().and_then(Path::parent).unwrap_or(Path::new("/cdrom")).join("pool")
}

fn boot_loader(c: &mut Ctx, d: &Devices) -> Result<(), String> {
    c.stage(10, "Installing the boot loader");
    if !c.plan.uefi && !c.uses_steps() {
        // BIOS: the BIOS GRUB package from the ISO's pool replaces the EFI one (offline)
        let pool = iso_pool(&c.plan.squashfs_path);
        let mut debs: Vec<String> = Vec::new();
        if let Ok(rd) = std::fs::read_dir(&pool) {
            for e in rd.flatten() {
                let n = e.file_name().to_string_lossy().to_string();
                if n.ends_with(".deb") {
                    if !c.dry() {
                        let to = c.t(&format!("/var/cache/nfua-pool/{n}"));
                        let _ = std::fs::create_dir_all(to.parent().unwrap_or(Path::new("/")));
                        std::fs::copy(e.path(), &to).map_err(|er| format!("copy {n}: {er}"))?;
                    }
                    debs.push(format!("/var/cache/nfua-pool/{n}"));
                }
            }
        }
        debs.sort();
        if c.dry() && debs.is_empty() {
            debs.push("/var/cache/nfua-pool/grub-pc_*.deb".into());
        }
        if !debs.is_empty() {
            c.emit("Installing the BIOS boot packages", 0.05, None, None);
            let mut args = vec!["apt-get", "install", "-y"];
            args.extend(debs.iter().map(String::as_str));
            c.chroot(&args, None)?;
        }
        if !c.dry() {
            let _ = std::fs::remove_dir_all(c.t("/var/cache/nfua-pool"));
        }
    }
    c.emit("Building the start-up image (initramfs)", 0.15, None, None);
    c.chroot(&["update-initramfs", "-u", "-k", "all"], None)?;
    c.emit("Installing GRUB", 0.55, None, None);
    if c.plan.uefi {
        let id = format!("--bootloader-id={}", pi::EFI_BOOTLOADER_ID);
        let mut args = vec!["grub-install", "--target=x86_64-efi", "--efi-directory=/boot/efi", id.as_str(), "--recheck", "--force"];
        if c.dry() || c.t("/usr/lib/grub/x86_64-efi-signed").is_dir() {
            args.push("--uefi-secure-boot");
        }
        c.chroot(&args, None)?;
    } else {
        c.chroot(&["grub-install", "--target=i386-pc", "--recheck", "--force", &d.disk], None)?;
    }
    c.emit("Writing the boot menu (other systems included)", 0.75, None, None);
    c.chroot(&["update-grub"], None)?;
    // the initrds hold no secrets, but are root-only on NFUA OS
    if !c.dry() {
        if let Ok(rd) = std::fs::read_dir(c.t("/boot")) {
            use std::os::unix::fs::PermissionsExt;
            for e in rd.flatten() {
                if e.file_name().to_string_lossy().starts_with("initrd.img-") {
                    let _ = std::fs::set_permissions(e.path(), std::fs::Permissions::from_mode(0o600));
                }
            }
        }
        let snaps = c.t(pi::RESTORE_SNAPSHOTS);
        if snaps.is_dir() {
            use std::os::unix::fs::PermissionsExt;
            let _ = std::fs::set_permissions(&snaps, std::fs::Permissions::from_mode(0o700));
        }
    }
    if c.uses_steps() {
        c.install_step("finish", 0.9)?;
    } else if c.plan.uefi {
        efi_finish(c, d)?;
    }
    c.emit("Boot loader installed", 1.0, None, None);
    Ok(())
}

/// Fallback path `EFI/BOOT/BOOTX64.EFI` (only when free or ours), `BOOTX64.CSV` with our name,
/// and exactly one firmware entry "NFUA OS" on the target EFI partition.
fn efi_finish(c: &mut Ctx, d: &Devices) -> Result<(), String> {
    let Some(efi) = d.efi.clone() else { return Ok(()) };
    c.emit("Naming the firmware boot entry \"NFUA OS\"", 0.85, None, None);
    let esp = c.t("/boot/efi");
    let ub = esp.join("EFI").join(pi::EFI_BOOTLOADER_ID);
    if !c.dry() && ub.join("shimx64.efi").is_file() {
        let efi_dir = ci_child(&esp, "EFI").unwrap_or_else(|| esp.join("EFI"));
        let boot = ci_child(&efi_dir, "BOOT").unwrap_or_else(|| efi_dir.join("BOOT"));
        let loader = ci_child(&boot, "BOOTX64.EFI");
        let mark = ci_child(&boot, "nfua-os-fallback.sha256");
        let mut sum = |p: &Path| c.ex.run("sha256sum", &[&p.to_string_lossy()], None).ok().and_then(|s| s.split_whitespace().next().map(String::from));
        let ours = match (&loader, &mark) {
            (None, _) => true,
            (Some(l), Some(m)) => {
                let want = std::fs::read_to_string(m).unwrap_or_default().split_whitespace().next().unwrap_or("").to_string();
                !want.is_empty() && sum(l).as_deref() == Some(want.as_str())
            }
            _ => false,
        };
        if ours {
            let _ = std::fs::create_dir_all(&boot);
            let l = loader.unwrap_or_else(|| boot.join("BOOTX64.EFI"));
            std::fs::copy(ub.join("shimx64.efi"), &l).map_err(|e| format!("fallback loader: {e}"))?;
            std::fs::copy(ub.join("grubx64.efi"), boot.join("grubx64.efi")).map_err(|e| format!("fallback GRUB: {e}"))?;
            if ub.join("mmx64.efi").is_file() {
                let _ = std::fs::copy(ub.join("mmx64.efi"), boot.join("mmx64.efi"));
            }
            if let Some(s) = sum(&l) {
                let _ = std::fs::write(mark.unwrap_or_else(|| boot.join("nfua-os-fallback.sha256")), format!("{s}  BOOTX64.EFI\n"));
            }
        } else {
            c.note("the fallback loader EFI/BOOT/BOOTX64.EFI belongs to another system: left as it is");
        }
        if ub.join("BOOTX64.CSV").is_file() {
            let _ = std::fs::write(ub.join("BOOTX64.CSV"), pi::bootx64_csv());
        }
    }
    // the firmware entry: ours first, then the old ones on this partition are dropped
    let disk = crate::probe::disk_of_partition(&efi).unwrap_or_default();
    let num = partition_number(&efi);
    let uuid = c.blkid("PARTUUID", &efi).map(|u| u.to_ascii_lowercase()).ok();
    let (Some(num), Some(uuid)) = (num, uuid.filter(|u| u.chars().all(|ch| ch.is_ascii_hexdigit() || ch == '-'))) else {
        c.note("no partition number or PARTUUID for the EFI partition: firmware entries left as they are");
        return Ok(());
    };
    if disk.is_empty() {
        return Ok(());
    }
    let listing = c.run("efibootmgr", &["-v"]).unwrap_or_default();
    let old = pi::efibootmgr_our_entries(&listing, &uuid, num);
    let n = num.to_string();
    let loader = format!("\\EFI\\{}\\shimx64.efi", pi::EFI_BOOTLOADER_ID);
    match c.run("efibootmgr", &["-q", "-c", "-d", &disk, "-p", &n, "-L", pi::DISTRIBUTOR, "-l", &loader]) {
        Ok(_) => {
            for id in old {
                let _ = c.run("efibootmgr", &["-q", "-b", &id, "-B"]);
            }
        }
        Err(e) => c.note(&format!("the firmware did not take the \"NFUA OS\" entry (locked or full NVRAM?): {e}")),
    }
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;
    use crate::plan::tests::{live_probe, plan};
    use std::sync::mpsc::channel;

    fn dry(plan: &InstallPlan, probe: &SystemProbe) -> (Result<RunReport, String>, Vec<ProgressEvent>) {
        dry_with(plan, probe, None)
    }

    pub(crate) const TEST_TARGET: &str = "/tmp/nfua-setup-root-test";

    fn dry_with(plan: &InstallPlan, probe: &SystemProbe, steps: Option<&str>) -> (Result<RunReport, String>, Vec<ProgressEvent>) {
        let (tx, rx) = channel();
        let opts = RunOptions {
            dry_run: true,
            dry_step_delay: Duration::ZERO,
            target_dir: PathBuf::from(TEST_TARGET),
            step_command: steps.map(PathBuf::from),
            steps_in_dry_run: steps.is_some(),
            step_timeouts: step_timeouts(None),
        };
        let r = run_install_with(plan, probe, &opts, tx);
        (r, rx.into_iter().collect())
    }

    fn has_cmd(r: &RunReport, needle: &str) -> bool {
        r.commands.iter().any(|c| c.contains(needle))
    }

    #[test]
    fn install_step_contract_uefi() {
        let mut p = plan(TargetMode::EraseDisk { disk: "/dev/sda".into() });
        p.oobe.scale = Some(1.5);
        p.oobe.theme = "dark".into();
        let (r, ev) = dry_with(&p, &live_probe(), Some(STEP_COMMAND));
        let r = r.unwrap();
        let steps: Vec<&str> = r
            .commands
            .iter()
            .filter_map(|c| c.strip_prefix("/usr/libexec/nfua-live/install-step "))
            .map(|c| c.split(' ').next().unwrap())
            .collect();
        assert_eq!(steps, ["espcheck", "clock", "removelive", "gpudriver", "defaults", "finish"], "UEFI: no bootpkg");
        assert!(r.commands.iter().all(|c| !c.contains("install-step") || c.ends_with(" /tmp/nfua-setup-root-test")));
        let idx = |n: &str| r.commands.iter().position(|c| c.contains(n)).unwrap_or_else(|| panic!("no {n}"));
        // the profile's sequence
        assert!(idx("mount -t vfat") < idx("install-step espcheck"));
        assert!(idx("install-step espcheck") < idx("unsquashfs"));
        assert!(idx("hwclock --systohc --utc") < idx("install-step clock"));
        assert!(idx("useradd") < idx("install-step removelive"));
        assert!(idx("install-step defaults") < idx("update-initramfs"));
        assert!(idx("update-grub") < idx("install-step finish"));
        // the built-in steps are not run as well
        assert!(!r.commands.iter().any(|c| c.contains("efibootmgr") || c.contains("nfua-hwsetup") || c.contains("apt-get purge") || c.contains("os-prober")));
        // the contract lines are logged in order
        let lines: Vec<&String> = r.log.iter().filter(|l| l.starts_with("nfua-setup: run ")).collect();
        assert_eq!(lines.len(), 6);
        assert_eq!(lines[0], "nfua-setup: run /usr/libexec/nfua-live/install-step espcheck /tmp/nfua-setup-root-test");
        assert_eq!(lines[5], "nfua-setup: run /usr/libexec/nfua-live/install-step finish /tmp/nfua-setup-root-test");
        assert!(ev.last().unwrap().done && ev.last().unwrap().error.is_none());
        // the new user's files
        for f in ["/home/anna/.config/nfua/session/keyboard.json", "/home/anna/.config/nfua/shell/scale.json", "/home/anna/.config/nfua/shell/theme.json"] {
            assert!(r.files.iter().any(|x| x == f), "{f} not written: {:?}", r.files);
        }
    }

    #[test]
    fn install_step_contract_bios_has_bootpkg_first() {
        let mut pr = live_probe();
        pr.uefi = false;
        let mut p = plan(TargetMode::EraseDisk { disk: "/dev/sda".into() });
        p.uefi = false;
        let (r, _) = dry_with(&p, &pr, Some(STEP_COMMAND));
        let r = r.unwrap();
        let steps: Vec<&str> = r.commands.iter().filter_map(|c| c.strip_prefix("/usr/libexec/nfua-live/install-step ")).map(|c| c.split(' ').next().unwrap()).collect();
        assert_eq!(steps, ["espcheck", "clock", "bootpkg", "removelive", "gpudriver", "defaults", "finish"]);
        assert!(!r.commands.iter().any(|c| c.contains("nfua-pool")), "the BIOS packages come from bootpkg");
    }

    #[test]
    fn target_prefix_and_timeouts() {
        let d1 = default_target_dir();
        let d2 = default_target_dir();
        assert!(d1.to_string_lossy().starts_with("/tmp/nfua-setup-root-"));
        assert!(d1.to_string_lossy().len() >= TARGET_PREFIX.len() + 12);
        assert_ne!(d1, d2, "target mount path must be unpredictable, not fixed PID");
        assert!(!d1.to_string_lossy().ends_with(&format!("-{}", std::process::id())));
        let priv_dir = create_private_temp_dir("/tmp/nfua-setup-test-priv-").unwrap();
        use std::os::unix::fs::PermissionsExt;
        assert_eq!(std::fs::metadata(&priv_dir).unwrap().permissions().mode() & 0o777, 0o700);
        let _ = std::fs::remove_dir(&priv_dir);
        let (tx, _rx) = channel();
        let opts = RunOptions { dry_run: true, target_dir: PathBuf::from("/mnt/x"), ..RunOptions::default() };
        let e = run_install_with(&plan(TargetMode::EraseDisk { disk: "/dev/sda".into() }), &live_probe(), &opts, tx).unwrap_err();
        assert!(e.contains("/tmp/nfua-setup-root-"), "{e}");
        let t = step_timeouts(Some(r#"{"step_timeouts": {"espcheck": 5, "finish": 0}}"#));
        assert_eq!(t[0], ("espcheck".to_string(), 5));
        assert_eq!(t.iter().find(|x| x.0 == "finish").unwrap().1, 1800, "0 is no limit: default");
        assert_eq!(step_timeouts(None).len(), 7);
        let profile = std::fs::read_to_string(concat!(env!("CARGO_MANIFEST_DIR"), "/tests/fixtures/setup-profile.json")).unwrap();
        let t = step_timeouts(Some(&profile));
        assert_eq!(t.iter().map(|x| x.0.as_str()).collect::<Vec<_>>(), ["espcheck", "clock", "bootpkg", "removelive", "gpudriver", "defaults", "finish"]);
        assert_eq!(t[0].1, 86400);
        assert_eq!(step_line(Path::new(STEP_COMMAND), "finish", Path::new("/tmp/nfua-setup-root-42")), "nfua-setup: run /usr/libexec/nfua-live/install-step finish /tmp/nfua-setup-root-42");
    }

    #[test]
    fn real_exec_step_timeout_stops_the_process() {
        let mut ex = RealExec::default();
        let start = Instant::now();
        let mut lines = Vec::new();
        let r = ex.run_lines_timeout("sh", &["-c", "echo started; sleep 30"], Duration::from_millis(300), &mut |l: &str| lines.push(l.to_string()));
        assert!(r.unwrap_err().contains("did not finish within"));
        assert!(start.elapsed() < Duration::from_secs(10));
        assert_eq!(lines, ["started"]);
        let r = ex.run_lines_timeout("sh", &["-c", "echo ok"], Duration::from_secs(20), &mut |_: &str| {});
        assert!(r.is_ok());
        let r = ex.run_lines_timeout("sh", &["-c", "echo bad >&2; exit 3"], Duration::from_secs(20), &mut |_: &str| {});
        assert!(r.unwrap_err().contains("bad"));
    }

    #[test]
    fn stages_sum_to_100() {
        let s: f32 = STAGES.iter().map(|s| s.1).sum();
        assert!((s - 100.0).abs() < 0.001);
    }

    #[test]
    fn unsquashfs_progress_parse() {
        assert_eq!(parse_unsquashfs_progress("42"), Some(42.0));
        assert_eq!(parse_unsquashfs_progress(" 100 "), Some(100.0));
        assert_eq!(parse_unsquashfs_progress("[=======|      ] 1234/5678  21%"), Some(21.0));
        assert_eq!(parse_unsquashfs_progress("Parallel unsquashfs: Using 8 processors"), None);
        assert_eq!(parse_unsquashfs_progress("130"), None);
        assert_eq!(parse_unsquashfs_progress("created 1234 files"), None);
        let (sp, eta) = copy_rate(10_000_000_000, 50.0, Duration::from_secs(20));
        assert_eq!(sp, Some(250.0));
        assert_eq!(eta, Some(20));
        assert_eq!(copy_rate(0, 50.0, Duration::from_secs(20)), (None, None));
        assert_eq!(copy_rate(1, 0.0, Duration::from_secs(20)), (None, None));
    }

    #[test]
    fn dry_run_erase_disk_uefi_stream() {
        let (r, ev) = dry(&plan(TargetMode::EraseDisk { disk: "/dev/sda".into() }), &live_probe());
        let r = r.unwrap();
        // events: monotonic percent, every stage seen, ends done at 100
        let mut last = -1.0;
        for e in &ev {
            assert!(e.percent + 0.001 >= last, "percent went back: {} -> {} ({})", last, e.percent, e.detail);
            last = e.percent;
            assert_eq!(e.step_count, STAGES.len());
            assert!(e.error.is_none());
        }
        let stages: std::collections::BTreeSet<usize> = ev.iter().map(|e| e.step_idx).collect();
        assert_eq!(stages.len(), STAGES.len(), "every stage reported");
        let end = ev.last().unwrap();
        assert!(end.done && end.percent == 100.0 && end.detail.contains("nothing was written"));
        assert_eq!(ev.iter().filter(|e| e.done).count(), 1);
        let copy: Vec<&ProgressEvent> = ev.iter().filter(|e| e.step_idx == 5 && e.detail.contains('%')).collect();
        assert!(copy.len() >= 20, "smooth copy progress");
        assert!(copy.last().unwrap().percent > 60.0);
        // commands, in order
        let idx = |n: &str| r.commands.iter().position(|c| c.contains(n)).unwrap_or_else(|| panic!("no {n}: {:#?}", r.commands));
        assert!(idx("wipefs --all --force /dev/sda") < idx("sfdisk"));
        assert!(idx("sfdisk") < idx("mkfs.vfat -F 32 -n EFI /dev/sda1"));
        assert!(has_cmd(&r, "mkfs.btrfs -f -L 'NFUA OS' /dev/sda2"));
        assert!(has_cmd(&r, "btrfs subvolume create /tmp/nfua-setup-root-test-top/@restore"));
        assert!(has_cmd(&r, "subvol=@log /dev/sda2 /tmp/nfua-setup-root-test/var/log"));
        assert!(has_cmd(&r, "mount -t vfat -o umask=0077 /dev/sda1 /tmp/nfua-setup-root-test/boot/efi"));
        assert!(idx("unsquashfs -f -percentage -d /tmp/nfua-setup-root-test /cdrom/casper/filesystem.squashfs") < idx("locale-gen"));
        assert!(has_cmd(&r, "mount -t efivarfs efivarfs /tmp/nfua-setup-root-test/sys/firmware/efi/efivars"));
        assert!(has_cmd(&r, "systemd-machine-id-setup --root=/tmp/nfua-setup-root-test"));
        assert!(has_cmd(&r, "useradd --create-home --user-group --shell /bin/bash --comment 'Anna Smith' --groups adm,cdrom,dip,lpadmin,plugdev,sudo,sambashare,systemd-journal anna"));
        assert!(has_cmd(&r, "chpasswd"));
        assert!(!r.commands.iter().any(|c| c.contains("secret pass")), "password never logged");
        assert!(has_cmd(&r, "apt-get purge -y --no-download"));
        assert!(has_cmd(&r, "nfua-hwsetup --distro --target /tmp/nfua-setup-root-test --ram-bytes 17179869184 --locale uk_UA.UTF-8 --timezone Europe/Kyiv"));
        assert!(idx("update-initramfs -u -k all") < idx("grub-install"));
        assert!(has_cmd(&r, "grub-install --target=x86_64-efi --efi-directory=/boot/efi --bootloader-id=ubuntu --recheck --force --uefi-secure-boot"));
        assert!(idx("grub-install") < idx("update-grub"));
        assert!(has_cmd(&r, "efibootmgr -q -c -d /dev/sda -p 1 -L 'NFUA OS' -l '\\EFI\\ubuntu\\shimx64.efi'"));
        assert!(idx("update-grub") < idx("sync"));
        // every mount is unmounted, in reverse order
        let mounts: Vec<String> = r.commands.iter().filter(|c| c.starts_with("mount ")).map(|c| c.rsplit(' ').next().unwrap().to_string()).collect();
        let umounts: Vec<String> = r.commands.iter().filter(|c| c.starts_with("umount ")).map(|c| c[7..].to_string()).collect();
        assert_eq!(mounts.len(), umounts.len());
        let top = "/tmp/nfua-setup-root-test-top".to_string();
        let mut rest: Vec<String> = mounts.into_iter().filter(|m| *m != top).collect();
        rest.reverse();
        let after_top: Vec<String> = umounts.into_iter().filter(|m| *m != top).collect();
        assert_eq!(after_top, rest, "reverse order");
        for f in ["/etc/fstab", "/etc/hostname", "/etc/lightdm/lightdm.conf", "/etc/default/grub", "/var/lib/nfua-install/clock.record"] {
            assert!(r.files.iter().any(|x| x == f), "{f} not written");
        }
        assert!(r.log.iter().any(|l| l.contains("subvol=@restore,nosuid,nodev")));
    }

    #[test]
    fn dry_run_replace_partition_keeps_esp() {
        let (r, _) = dry(
            &plan(TargetMode::ReplacePartition { root_part: "/dev/nvme0n1p4".into(), efi_part: Some("/dev/nvme0n1p1".into()) }),
            &live_probe(),
        );
        let r = r.unwrap();
        assert!(!has_cmd(&r, "sfdisk") && !has_cmd(&r, "wipefs"), "partition table untouched");
        assert!(!has_cmd(&r, "mkfs.vfat"), "the shared ESP is never formatted");
        assert!(has_cmd(&r, "mkfs.btrfs -f -L 'NFUA OS' /dev/nvme0n1p4"));
        assert!(!r.commands.iter().any(|c| c.contains("mkfs") && c.contains("nvme0n1p3")));
        assert!(has_cmd(&r, "efibootmgr -q -c -d /dev/nvme0n1 -p 1"));
    }

    #[test]
    fn dry_run_bios_ext4() {
        let mut pr = live_probe();
        pr.uefi = false;
        let mut p = plan(TargetMode::EraseDisk { disk: "/dev/sda".into() });
        p.uefi = false;
        p.root_fs = RootFs::Ext4;
        p.account.autologin = true;
        let (r, ev) = dry(&p, &pr);
        let r = r.unwrap();
        assert!(ev.last().unwrap().done);
        assert!(has_cmd(&r, "sfdisk --wipe always --wipe-partitions always /dev/sda"));
        assert!(has_cmd(&r, "mkfs.ext4 -F -q -L 'NFUA OS' /dev/sda1"));
        assert!(!has_cmd(&r, "btrfs subvolume") && !has_cmd(&r, "mkfs.vfat") && !has_cmd(&r, "efivarfs"));
        assert!(has_cmd(&r, "apt-get install -y /var/cache/nfua-pool/"), "BIOS GRUB from the ISO pool");
        assert!(has_cmd(&r, "grub-install --target=i386-pc --recheck --force /dev/sda"));
        assert!(!has_cmd(&r, "efibootmgr"));
        assert!(has_cmd(&r, "groupadd --force --system autologin"));
        assert!(has_cmd(&r, ",autologin anna"));
        assert!(r.log.iter().any(|l| l.contains("/\text4\tdefaults,noatime,errors=remount-ro")));
    }

    #[test]
    fn refused_plan_sends_error_event() {
        let (r, ev) = dry(&plan(TargetMode::EraseDisk { disk: "/dev/sdb".into() }), &live_probe());
        let e = r.unwrap_err();
        assert!(e.contains("live medium"));
        assert_eq!(ev.len(), 1);
        assert!(ev[0].done && ev[0].error.as_deref() == Some(e.as_str()));
    }

    #[test]
    fn real_run_refused_under_automation_or_without_root() {
        // the test runner never has root here, and may run under automation: either refusal is fine,
        // and neither touches anything
        let (tx, rx) = channel();
        // a path that never exists: even as root outside automation the run stops before any write
        let mut p = plan(TargetMode::EraseDisk { disk: "/dev/sda".into() });
        p.squashfs_path = "/nonexistent/nfua-setup-test.squashfs".into();
        let r = run_install(&p, &live_probe(), false, tx);
        let e = r.unwrap_err();
        assert!(e.contains("automation") || e.contains("root") || e.contains("not found"), "{e}");
        assert!(rx.into_iter().last().unwrap().done);
    }

    #[test]
    fn mount_guard_dry_reverse_and_partial() {
        let mut ex = DryExec::default();
        let mut g = MountGuard::new(true);
        for d in ["/t", "/t/home", "/t/boot/efi", "/t/proc"] {
            g.mount(&mut ex, &["--bind"], "x", Path::new(d)).unwrap();
        }
        g.unmount_from(Path::new("/t/boot/efi"), &mut ex).unwrap();
        assert_eq!(g.mounted(), [PathBuf::from("/t"), PathBuf::from("/t/home")]);
        assert!(g.release(Some(&mut ex)).is_empty());
        let um: Vec<&String> = ex.commands.iter().filter(|c| c.starts_with("umount")).collect();
        assert_eq!(um, ["umount /t/proc", "umount /t/boot/efi", "umount /t/home", "umount /t"]);
        assert!(g.mounted().is_empty());
    }

    #[test]
    fn cmdline_quoting() {
        assert_eq!(cmdline("a", &["b c", "d", "it's", ""]), "a 'b c' d 'it'\\''s' ''");
    }

    #[test]
    fn leftovers_skip_owned_files() {
        let t = crate::testutil::TempDir::new("leftovers");
        let r = t.path();
        for f in ["etc/modprobe.d/nvidia-graphics.conf", "etc/modprobe.d/other.conf", "usr/lib/systemd/system/nvidia-persistenced.service", "usr/bin/prime-select", "etc/prime-discrete"] {
            std::fs::create_dir_all(r.join(f).parent().unwrap()).unwrap();
            std::fs::write(r.join(f), "").unwrap();
        }
        std::fs::create_dir_all(r.join("var/lib/dpkg/info")).unwrap();
        std::fs::write(r.join("var/lib/dpkg/info/nvidia-compute-utils.list"), "/lib/systemd/system/nvidia-persistenced.service\n").unwrap();
        assert_eq!(nvidia_leftovers(r), ["/etc/modprobe.d/nvidia-graphics.conf", "/etc/prime-discrete", "/usr/bin/prime-select"]);
    }

    #[test]
    fn dry_run_shrink_ntfs_and_ext4() {
        use crate::plan::GIB;
        let mut pr = live_probe();
        pr.disks[2].partitions[2].used_bytes = Some(150 * GIB);
        let p = plan(TargetMode::ShrinkAndInstallAlong {
            source_part: "/dev/nvme0n1p3".into(),
            efi_part: Some("/dev/nvme0n1p1".into()),
            new_existing_bytes: 300 * GIB,
            nfua_alloc_bytes: 200 * GIB,
        });
        let (r, ev) = dry(&p, &pr);
        let r = r.unwrap();
        assert!(ev.last().unwrap().done && ev.last().unwrap().error.is_none());
        let idx = |n: &str| r.commands.iter().position(|c| c.contains(n)).unwrap_or_else(|| panic!("no {n}: {:#?}", r.commands));
        assert!(idx("sfdisk --no-act --no-reread /dev/nvme0n1") < idx("ntfsinfo -m /dev/nvme0n1p3"));
        assert!(idx("ntfsinfo -m /dev/nvme0n1p3") < idx("ntfsresize --no-action --no-progress-bar --size 307200Mi /dev/nvme0n1p3"));
        assert!(!r.commands.iter().any(|c| c.contains("ntfsresize") && c.contains("--no-action") && c.contains("--force")), "ntfsresize pre-check must NOT pass --force");
        assert!(idx("ntfsresize --no-action --no-progress-bar --size 307200Mi /dev/nvme0n1p3") < idx("ntfsresize --force --size 307200Mi /dev/nvme0n1p3"));
        assert!(idx("ntfsresize --force --size 307200Mi /dev/nvme0n1p3") < idx("sfdisk --no-reread -N 3 /dev/nvme0n1"));
        assert!(idx("sfdisk --no-reread -N 3 /dev/nvme0n1") < idx("sfdisk --no-reread --append /dev/nvme0n1"));
        assert!(r.log.iter().any(|l| l.contains("start=") && l.contains("size=")));
        assert!(r.log.iter().any(|l| l.contains("GRUB_TIMEOUT_STYLE=menu, GRUB_TIMEOUT=5")));
        // nvme0n1 in live_probe() has p1..=p5, so the new partition is p6
        assert!(has_cmd(&r, "mkfs.btrfs -f -L 'NFUA OS' /dev/nvme0n1p6"));
        assert!(!has_cmd(&r, "mkfs.vfat"), "existing ESP is never formatted");
        assert!(has_cmd(&r, "mount -t vfat -o umask=0077 /dev/nvme0n1p1"));

        // ext4 shrink + gap filling (when p2 is absent, p2 is reused cleanly)
        let mut pr_gap = pr.clone();
        pr_gap.disks[2].partitions.remove(1);
        pr_gap.disks[2].partitions[2].used_bytes = Some(30 * GIB);
        let p_ext = plan(TargetMode::ShrinkAndInstallAlong {
            source_part: "/dev/nvme0n1p4".into(),
            efi_part: Some("/dev/nvme0n1p1".into()),
            new_existing_bytes: 60 * GIB,
            nfua_alloc_bytes: 40 * GIB,
        });
        let (r_ext, _) = dry(&p_ext, &pr_gap);
        let r_ext = r_ext.unwrap();
        let idx_e = |n: &str| r_ext.commands.iter().position(|c| c.contains(n)).unwrap_or_else(|| panic!("no {n}: {:#?}", r_ext.commands));
        assert!(idx_e("sfdisk --no-act --no-reread /dev/nvme0n1") < idx_e("e2fsck -f -p /dev/nvme0n1p4"));
        assert!(idx_e("e2fsck -f -p /dev/nvme0n1p4") < idx_e("resize2fs /dev/nvme0n1p4 61440M"));
        assert!(idx_e("resize2fs /dev/nvme0n1p4 61440M") < idx_e("sfdisk --no-reread -N 4 /dev/nvme0n1"));
        assert!(has_cmd(&r_ext, "mkfs.btrfs -f -L 'NFUA OS' /dev/nvme0n1p2"));

        // BIOS shrink (no ESP; GPT disk with BIOS boot partition)
        let mut pr_bios = live_probe();
        pr_bios.uefi = false;
        pr_bios.disks[2].partitions[1].parttype = crate::probe::BIOS_GRUB_PARTTYPE.into();
        pr_bios.disks[2].partitions[2].used_bytes = Some(150 * GIB);
        let mut p_bios = plan(TargetMode::ShrinkAndInstallAlong {
            source_part: "/dev/nvme0n1p3".into(),
            efi_part: None,
            new_existing_bytes: 300 * GIB,
            nfua_alloc_bytes: 200 * GIB,
        });
        p_bios.uefi = false;
        let (r_bios, _) = dry(&p_bios, &pr_bios);
        let r_bios = r_bios.unwrap();
        assert!(!has_cmd(&r_bios, "mount -t vfat"));
        assert!(has_cmd(&r_bios, "grub-install --target=i386-pc --recheck --force /dev/nvme0n1"));
    }

    #[test]
    fn dry_run_luks2_encryption_commands_and_crypttab() {
        // P0-1: UEFI + LUKS2 uses EraseDisk with p1=512M ESP, p2=1024M ext4 /boot, p3=LUKS2 root,
        // mounts /boot before /boot/efi, writes KEYMAP=y, and NEVER writes 60-nfua-luks.cfg.
        let pr = live_probe();
        let mut p = plan(TargetMode::EraseDisk { disk: "/dev/sda".into() });
        p.encrypt_luks2 = true;
        p.luks_passphrase = "TopSecret#Luks2Pass".into();
        let (r, ev) = dry(&p, &pr);
        let r = r.unwrap();
        assert!(ev.last().unwrap().done && ev.last().unwrap().error.is_none());
        let idx = |n: &str| r.commands.iter().position(|c| c.contains(n)).unwrap_or_else(|| panic!("no {n}: {:#?}", r.commands));
        let boot_mkfs = idx("mkfs.ext4 -F -q -L 'NFUA BOOT' /dev/sda2");
        let fmt_pos = idx("cryptsetup luksFormat --type luks2 --cipher aes-xts-plain64 --key-size 512 --hash sha512 --pbkdf argon2id --batch-mode --key-file - /dev/sda3");
        let open_pos = idx("cryptsetup open --key-file - /dev/sda3 cryptroot");
        let mkfs_pos = idx("mkfs.btrfs -f -L 'NFUA OS' /dev/mapper/cryptroot");
        let mount_boot = idx("mount -t ext4 -o defaults /dev/sda2 /tmp/nfua-setup-root-test/boot");
        let mount_efi = idx("mount -t vfat -o umask=0077 /dev/sda1 /tmp/nfua-setup-root-test/boot/efi");
        let initrd_pos = idx("update-initramfs -u -k all");
        let close_pos = idx("cryptsetup close cryptroot");
        assert!(boot_mkfs < fmt_pos && fmt_pos < open_pos && open_pos < mkfs_pos);
        assert!(mount_boot < mount_efi, "/boot MUST mount before /boot/efi");
        assert!(mkfs_pos < initrd_pos && initrd_pos < close_pos);
        let last_umount = r.commands.iter().rposition(|c| c.starts_with("umount ")).unwrap();
        assert!(last_umount < close_pos, "cryptsetup close must happen after all unmounts");
        assert!(r.files.iter().any(|f| f == "/etc/crypttab"));
        assert!(r.files.iter().any(|f| f == "/etc/initramfs-tools/initramfs.conf"));
        assert!(!r.files.iter().any(|f| f.contains("60-nfua-luks.cfg")), "separate /boot must NOT emit GRUB_ENABLE_CRYPTODISK");
        assert!(r.log.iter().any(|l| l.contains("KEYMAP=y")));
        assert!(r.log.iter().any(|l| l.contains("\t/boot\text4\tdefaults\t0\t2")));
        assert!(r.log.iter().any(|l| l.contains("cryptroot\tUUID=00000000-0000-4000-8000-00000000d7e5\tnone\tluks,discard")));
        assert!(r.log.iter().any(|l| l.contains("UUID=11111111-2222-4000-8000-00000000c207\t/\tbtrfs")));
        assert!(!r.commands.iter().any(|c| c.contains("TopSecret#Luks2Pass")));
        assert!(!r.log.iter().any(|l| l.contains("TopSecret#Luks2Pass")));

        // BIOS + EraseDisk + LUKS2: p1=1024M bootable ext4 /boot, p2=LUKS2 root, zero cryptodisk drop-in
        let mut pr_bios = live_probe();
        pr_bios.uefi = false;
        let mut p_bios = p.clone();
        p_bios.uefi = false;
        let (r_b, _) = dry(&p_bios, &pr_bios);
        let r_b = r_b.unwrap();
        assert!(has_cmd(&r_b, "mkfs.ext4 -F -q -L 'NFUA BOOT' /dev/sda1"));
        assert!(has_cmd(&r_b, "cryptsetup luksFormat --type luks2 --cipher aes-xts-plain64 --key-size 512 --hash sha512 --pbkdf argon2id --batch-mode --key-file - /dev/sda2"));
        assert!(!r_b.files.iter().any(|f| f.contains("60-nfua-luks.cfg")));
        assert!(r_b.log.iter().any(|l| l.contains("\t/boot\text4\tdefaults\t0\t2")));
    }

    #[test]
    fn real_exec_allow_codes_and_sparse_sfdisk_validation() {
        let mut ex = RealExec::default();
        // Accepts code 0 and 1, rejects code 2, and uses stdout fallback when stderr is empty
        assert_eq!(ex.run_allow_codes("sh", &["-c", "echo ok; exit 1"], None, &[0, 1]).unwrap(), (1, "ok\n".into()));
        let err = ex.run_allow_codes("sh", &["-c", "echo fatal-stdout-reason; exit 4"], None, &[0, 1]).unwrap_err();
        assert!(err.contains("fatal-stdout-reason"), "{err}");

        // Verify sparse-image GPT sfdisk -J / --no-act / --append / readback AND 4-primary MBR refusal
        let td = crate::testutil::TempDir::new("sfdisk-real");
        let gpt_img = td.path().join("gpt.img");
        std::fs::OpenOptions::new().create(true).write(true).truncate(true).open(&gpt_img).unwrap().set_len(26 * 1024 * 1024 * 1024).unwrap();
        let gpt_s = format!(
            "label: gpt\nstart=2048, size={}, type=EBD0A0A2-B9E5-4433-87C0-68B6B72699C7\n",
            25 * 1024 * 1024 * 1024u64 / 512
        );
        ex.run("sfdisk", &[gpt_img.to_str().unwrap()], Some(&gpt_s)).unwrap();
        let before_j = ex.run("sfdisk", &["-J", gpt_img.to_str().unwrap()], None).unwrap();
        let before_tbl = crate::shrink::parse_sfdisk_json(&before_j).unwrap();
        let p1 = before_tbl.partitions[0].node.clone();
        let dump = ex.run("sfdisk", &["-d", gpt_img.to_str().unwrap()], None).unwrap();
        let geom = crate::shrink::compute_shrink_sfdisk_geom(&before_tbl, &p1, 4 * crate::plan::GIB, 20 * crate::plan::GIB).unwrap();
        let noact_s = crate::shrink::build_sfdisk_noact_script(&dump, &p1, &geom).unwrap();
        let noact_out = ex.run("sfdisk", &["--no-act", "--no-reread", gpt_img.to_str().unwrap()], Some(&noact_s)).unwrap();
        crate::shrink::verify_sfdisk_noact_output(&noact_out, before_tbl.partitions.len()).unwrap();

        // Execute shrink + append on the temp file (no kernel partition devices involved) and verify readback via sfdisk -J
        let shrink_s = format!("size={}\n", geom.new_existing_sectors);
        ex.run("sfdisk", &["--no-reread", "-N", "1", gpt_img.to_str().unwrap()], Some(&shrink_s)).unwrap();
        let add_s = format!("start={}, size={}, type={}\n", geom.new_start_sector, geom.create_sectors, LINUX_PARTTYPE.to_ascii_uppercase());
        ex.run("sfdisk", &["--no-reread", "--append", gpt_img.to_str().unwrap()], Some(&add_s)).unwrap();
        let after_j = ex.run("sfdisk", &["-J", gpt_img.to_str().unwrap()], None).unwrap();
        let after_tbl = crate::shrink::parse_sfdisk_json(&after_j).unwrap();
        let new_node = crate::shrink::find_new_sfdisk_partition(&before_tbl, &after_tbl, geom.new_start_sector).unwrap();
        assert_eq!(after_tbl.partitions.len(), 2);
        assert!(new_node.ends_with('2'), "{new_node}");

        // 4-primary MBR image: sfdisk --no-act catches silent "All partitions used."
        let mbr_img = td.path().join("mbr4.img");
        std::fs::OpenOptions::new().create(true).write(true).truncate(true).open(&mbr_img).unwrap().set_len(128 * 1024 * 1024).unwrap();
        let mbr_s = "label: dos\nstart=2048, size=40960, type=7\nstart=43008, size=20480, type=83\nstart=63488, size=20480, type=83\nstart=83968, size=20480, type=83\n";
        ex.run("sfdisk", &[mbr_img.to_str().unwrap()], Some(mbr_s)).unwrap();
        let out = ex.run("sfdisk", &["--no-act", "--no-reread", "--append", mbr_img.to_str().unwrap()], Some("size=20480, type=83\n")).unwrap();
        assert!(crate::shrink::verify_sfdisk_noact_output(&out, 4).is_err());
    }

    #[test]
    fn dry_run_language_extras_online_cjk_complex_and_offline() {
        // 1. Japanese online -> apt-get install -y exact packages + /etc/environment.d/65-nfua-ime.conf
        let mut pr_on = live_probe();
        pr_on.online = true;
        let mut p_ja = plan(TargetMode::EraseDisk { disk: "/dev/sda".into() });
        p_ja.locale_code = "ja".into();
        p_ja.region = crate::system::region_for_locale("ja").unwrap();
        p_ja.install_lang_extras = true;
        let (r_ja, ev_ja) = dry(&p_ja, &pr_on);
        let r_ja = r_ja.unwrap();
        assert!(ev_ja.last().unwrap().done && ev_ja.last().unwrap().error.is_none());
        assert!(has_cmd(&r_ja, "apt-get update"));
        assert!(has_cmd(
            &r_ja,
            "apt-get install -y fcitx5 fcitx5-mozc fcitx5-frontend-gtk3 fcitx5-frontend-gtk4 fcitx5-frontend-qt6 fonts-noto-cjk"
        ));
        assert!(r_ja.files.iter().any(|f| f == "/etc/environment.d/65-nfua-ime.conf"));
        assert!(r_ja.files.iter().any(|f| f == "/etc/skel/.config/environment.d/65-nfua-ime.conf"));
        assert!(r_ja.files.iter().any(|f| f == "/home/anna/.config/environment.d/65-nfua-ime.conf"));
        assert!(r_ja.log.iter().any(|l| l.contains("GTK_IM_MODULE=fcitx") && l.contains("QT_IM_MODULE=fcitx") && l.contains("XMODIFIERS=@im=fcitx")));

        // 2. Complex script (Thai) online -> apt-get install fonts-noto-core fonts-noto-extra, NO 65-nfua-ime.conf
        let mut p_th = plan(TargetMode::EraseDisk { disk: "/dev/sda".into() });
        p_th.locale_code = "th".into();
        p_th.region = crate::system::region_for_locale("th").unwrap();
        p_th.install_lang_extras = true;
        let (r_th, _) = dry(&p_th, &pr_on);
        let r_th = r_th.unwrap();
        assert!(has_cmd(&r_th, "apt-get install -y fonts-noto-core fonts-noto-extra"));
        assert!(!r_th.files.iter().any(|f| f.contains("65-nfua-ime.conf")));

        // 3. Japanese offline -> skips apt-get install & does not write 65-nfua-ime.conf
        let mut pr_off = live_probe();
        pr_off.online = false;
        let (r_off, _) = dry(&p_ja, &pr_off);
        let r_off = r_off.unwrap();
        assert!(!has_cmd(&r_off, "fcitx5-mozc"));
        assert!(!r_off.files.iter().any(|f| f.contains("65-nfua-ime.conf")));
        assert!(r_off.log.iter().any(|l| l.contains("offline")));

        // 4. Standard Latin/Cyrillic (uk) -> never queues extras even if online
        let mut p_uk = plan(TargetMode::EraseDisk { disk: "/dev/sda".into() });
        p_uk.install_lang_extras = true;
        let (r_uk, _) = dry(&p_uk, &pr_on);
        let r_uk = r_uk.unwrap();
        assert!(!has_cmd(&r_uk, "apt-get install -y fonts-noto"));
        assert!(!r_uk.files.iter().any(|f| f.contains("65-nfua-ime.conf")));
    }

    #[test]
    fn root_mount_check_and_kept_home_symlink_refusal() {
        let td = crate::testutil::TempDir::new("laser3-runner");
        let root = td.path();
        assert!(check_root_mount_empty(root).is_ok());
        std::fs::create_dir(root.join("lost+found")).unwrap();
        assert!(check_root_mount_empty(root).is_ok(), "lost+found is permitted on fresh ext4");
        std::fs::create_dir(root.join("etc")).unwrap();
        assert!(check_root_mount_empty(root).unwrap_err().contains("non-empty root filesystem"));

        let uid = unsafe { libc::geteuid() };
        let gid = unsafe { libc::getegid() };
        let home = root.join("home-alice");
        let elsewhere = root.join("elsewhere");
        std::fs::create_dir(&home).unwrap();
        std::fs::create_dir(&elsewhere).unwrap();
        std::os::unix::fs::symlink(&elsewhere, home.join(".config")).unwrap();
        assert!(
            write_user_home_file_safe(&home, ".config/nfua/locale.json", b"{\"locale\":\"en\"}", uid, gid).is_err(),
            "symlink directory in kept /home must be refused"
        );
        std::fs::remove_file(home.join(".config")).unwrap();
        write_user_home_file_safe(&home, ".config/nfua/locale.json", b"{\"locale\":\"uk\"}", uid, gid).unwrap();
        assert_eq!(std::fs::read_to_string(home.join(".config/nfua/locale.json")).unwrap(), "{\"locale\":\"uk\"}");
        assert_eq!(std::fs::read_dir(&elsewhere).unwrap().count(), 0);
    }
}
