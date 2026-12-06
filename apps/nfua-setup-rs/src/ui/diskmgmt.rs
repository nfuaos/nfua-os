//! "Edit partitions…" on the disk page: open the NFUA partition editor (`nfua-diskmgmt`) in the
//! live user's desktop session.
//!
//! The installer runs as root (`sudo -n` or `pkexec`), while the partition editor belongs in the
//! live user's session: their session bus (disk service + authorization prompts), their theme
//! and their X authority. So as root the editor is started through `runuser` as that user, with
//! the session's environment spelled out; otherwise it is started as is.

/// The partition editor on the live system.
pub const DISKMGMT_BIN: &str = "/usr/bin/nfua-diskmgmt";
/// The command name when no user switch is needed (found on `PATH`).
pub const DISKMGMT_NAME: &str = "nfua-diskmgmt";

/// The desktop user behind the root installer.
#[derive(Debug, Clone, PartialEq, Eq)]
pub struct LiveUser {
    pub name: String,
    pub uid: u32,
    pub home: String,
}

/// What the launch looks at: who runs the installer and the session it was started from.
#[derive(Debug, Clone, Default, PartialEq, Eq)]
pub struct LaunchEnv {
    pub euid: u32,
    /// `SUDO_USER`
    pub sudo_user: Option<String>,
    /// `PKEXEC_UID`
    pub pkexec_uid: Option<u32>,
    /// `DISPLAY`
    pub display: Option<String>,
    /// `XAUTHORITY`
    pub xauthority: Option<String>,
}

impl LaunchEnv {
    /// This process's identity and session environment.
    pub fn current() -> Self {
        let var = |k: &str| std::env::var(k).ok().filter(|v| !v.is_empty());
        LaunchEnv {
            // SAFETY: geteuid has no preconditions and cannot fail.
            euid: unsafe { libc::geteuid() },
            sudo_user: var("SUDO_USER"),
            pkexec_uid: var("PKEXEC_UID").and_then(|v| v.parse().ok()),
            display: var("DISPLAY"),
            xauthority: var("XAUTHORITY"),
        }
    }
}

/// One `/etc/passwd` entry: (name, uid, home).
fn passwd_entries(passwd: &str) -> impl Iterator<Item = (&str, u32, &str)> {
    passwd.lines().filter_map(|l| {
        let f: Vec<&str> = l.split(':').collect();
        if f.len() < 7 || f[0].is_empty() {
            return None;
        }
        Some((f[0], f[2].parse().ok()?, f[5]))
    })
}

/// The live desktop user from `SUDO_USER` (else `PKEXEC_UID`), looked up in `passwd`. Root or
/// an unknown user is no live user.
pub fn live_user(env: &LaunchEnv, passwd: &str) -> Option<LiveUser> {
    let found = match (&env.sudo_user, env.pkexec_uid) {
        (Some(name), _) => passwd_entries(passwd).find(|e| e.0 == name),
        (None, Some(uid)) => passwd_entries(passwd).find(|e| e.1 == uid),
        (None, None) => None,
    };
    found.filter(|e| e.1 != 0).map(|(name, uid, home)| LiveUser { name: name.into(), uid, home: home.into() })
}

/// The exact argv that opens the partition editor.
///
/// As root with a known live user:
/// `runuser -u USER -- env [DISPLAY=…] XAUTHORITY=… DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/UID/bus
/// XDG_RUNTIME_DIR=/run/user/UID /usr/bin/nfua-diskmgmt`. Otherwise just `nfua-diskmgmt`.
pub fn diskmgmt_command(env: &LaunchEnv, user: Option<&LiveUser>) -> Vec<String> {
    let Some(u) = user.filter(|_| env.euid == 0) else {
        return vec![DISKMGMT_NAME.into()];
    };
    let run = format!("/run/user/{}", u.uid);
    let mut v: Vec<String> = vec!["runuser".into(), "-u".into(), u.name.clone(), "--".into(), "env".into()];
    if let Some(d) = &env.display {
        v.push(format!("DISPLAY={d}"));
    }
    // sudo may keep root's own authority file: the user's one is what their session uses
    let xauth = env.xauthority.clone().filter(|x| !x.starts_with("/root/")).unwrap_or_else(|| format!("{}/.Xauthority", u.home.trim_end_matches('/')));
    v.push(format!("XAUTHORITY={xauth}"));
    v.push(format!("DBUS_SESSION_BUS_ADDRESS=unix:path={run}/bus"));
    v.push(format!("XDG_RUNTIME_DIR={run}"));
    v.push(DISKMGMT_BIN.into());
    v
}

/// The argv for this process (reads `/etc/passwd`).
pub fn command_for_this_session() -> Vec<String> {
    let env = LaunchEnv::current();
    let passwd = std::fs::read_to_string("/etc/passwd").unwrap_or_default();
    let user = live_user(&env, &passwd);
    diskmgmt_command(&env, user.as_ref())
}

/// Start the editor detached (own process group, no stdio); a thread reaps it when it exits.
pub fn spawn_detached(argv: &[String]) -> Result<(), String> {
    use std::os::unix::process::CommandExt;
    use std::process::{Command, Stdio};
    let (bin, args) = argv.split_first().ok_or("empty command")?;
    let mut child = Command::new(bin)
        .args(args)
        .stdin(Stdio::null())
        .stdout(Stdio::null())
        .stderr(Stdio::null())
        .process_group(0)
        .spawn()
        .map_err(|e| format!("{bin}: {e}"))?;
    let _ = std::thread::Builder::new().name("nfua-diskmgmt-reaper".into()).spawn(move || {
        let _ = child.wait();
    });
    Ok(())
}

#[cfg(test)]
mod tests {
    use super::*;

    const PASSWD: &str = "root:x:0:0:root:/root:/bin/bash\nnobody:x:65534:65534:nobody:/nonexistent:/usr/sbin/nologin\nlive:x:1000:1000:Live session user,,,:/home/live:/bin/bash\nbroken line\n";

    fn env(euid: u32, sudo: Option<&str>, pk: Option<u32>) -> LaunchEnv {
        LaunchEnv { euid, sudo_user: sudo.map(String::from), pkexec_uid: pk, display: Some(":7".into()), xauthority: None }
    }

    #[test]
    fn root_with_sudo_user() {
        let e = env(0, Some("live"), None);
        let u = live_user(&e, PASSWD);
        assert_eq!(u, Some(LiveUser { name: "live".into(), uid: 1000, home: "/home/live".into() }));
        assert_eq!(
            diskmgmt_command(&e, u.as_ref()),
            [
                "runuser",
                "-u",
                "live",
                "--",
                "env",
                "DISPLAY=:7",
                "XAUTHORITY=/home/live/.Xauthority",
                "DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus",
                "XDG_RUNTIME_DIR=/run/user/1000",
                DISKMGMT_BIN,
            ]
        );
        // the session's own authority file is kept; root's is not
        let e2 = LaunchEnv { xauthority: Some("/run/user/1000/xauth_abc".into()), ..e.clone() };
        assert!(diskmgmt_command(&e2, u.as_ref()).contains(&"XAUTHORITY=/run/user/1000/xauth_abc".to_string()));
        let e3 = LaunchEnv { xauthority: Some("/root/.Xauthority".into()), ..e };
        assert!(diskmgmt_command(&e3, u.as_ref()).contains(&"XAUTHORITY=/home/live/.Xauthority".to_string()));
    }

    #[test]
    fn root_with_pkexec_uid() {
        let e = LaunchEnv { display: None, ..env(0, None, Some(1000)) };
        let u = live_user(&e, PASSWD);
        assert_eq!(u.as_ref().map(|u| u.name.as_str()), Some("live"));
        let argv = diskmgmt_command(&e, u.as_ref());
        assert_eq!(&argv[..5], ["runuser", "-u", "live", "--", "env"]);
        assert!(!argv.iter().any(|a| a.starts_with("DISPLAY=")), "no display is invented");
        assert!(argv.contains(&"DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus".to_string()));
        assert!(argv.contains(&"XDG_RUNTIME_DIR=/run/user/1000".to_string()));
        assert_eq!(argv.last().map(String::as_str), Some(DISKMGMT_BIN));
    }

    #[test]
    fn plain_command_without_a_live_user() {
        // not root: start it directly
        let e = env(1000, Some("live"), None);
        assert_eq!(diskmgmt_command(&e, live_user(&e, PASSWD).as_ref()), [DISKMGMT_NAME]);
        // root, but started from a root shell or by an unknown user
        for e in [env(0, None, None), env(0, Some("root"), None), env(0, None, Some(0)), env(0, Some("ghost"), None), env(0, None, Some(4242))] {
            assert_eq!(live_user(&e, PASSWD), None, "{e:?}");
            assert_eq!(diskmgmt_command(&e, None), [DISKMGMT_NAME]);
        }
    }
}
