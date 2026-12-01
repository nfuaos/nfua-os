# NFUA Authentication Agent (`nfua-polkit-agent`)

Native user-space PolicyKit authentication agent for NFUA OS.

## Architecture
- **User-space D-Bus agent**: Exports `org.freedesktop.PolicyKit1.AuthenticationAgent` at
  `/org/nfua/PolicyKit1/AuthenticationAgent` and registers with `org.freedesktop.PolicyKit1.Authority`.
- **Standard Polkit helper**: Delegates PAM verification to `/run/polkit/agent-helper.socket` or
  `/usr/lib/polkit-1/polkit-agent-helper-1` with zero custom setuid code and zero secret logging.
- **Zero idle overhead**: No tray icon (never spawns a blank/ghost icon) and builds the dialog on
  demand only while an authorization request is active.
- **Adaptive UI**:
  - Accent header banner for standard admin actions; amber warning banner for destructive or
    disk-modifying actions (`udisks2`, format/partition, bootloader, disk/device management).
  - Self-drawn vector NFUA Shield, expandable `Details`, password Show/Hide toggle, live Caps Lock
    warning, live keyboard layout pill (`EN` / `UA`), identity selector, and live Dark/Light + Accent sync.

## Command Line
```
nfua-polkit-agent --daemon                 run resident authentication agent
nfua-polkit-agent --demo [--destructive]   open read-only UI preview
nfua-polkit-agent --status [--json]        print daemon status JSON
nfua-polkit-agent --quit                   stop the running agent daemon
nfua-polkit-agent --version | --help
```

## Tests
Run `tests/all.sh` inside the NFUA test harness:
```
prlimit --core=1:1 bash tests/all.sh
```
