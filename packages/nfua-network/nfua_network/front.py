"""The light front end: command-line answers without Qt, hand-over to a running copy, else start the window.

    nfua-network [--page status|ethernet|wifi|airplane|hotspot|vpn|proxy|adapters|reset]
    nfua-network --import FILE | --import-vpn FILE Add a VPN connection from a WireGuard / OpenVPN / plugin file
    nfua-network --properties NAME|UUID|IFACE      Properties of a connection profile
    nfua-network --details IFACE                   Status of an adapter
    nfua-network --local-ip [--json]               Primary local IP address (read-only)
    nfua-network --list [--json]                   everything NetworkManager knows (read-only)
    nfua-network --plan WHAT ... [--json]          what a change would write and how it is warned about (read-only)
    nfua-network --status | --get KEY | --set KEY=VALUE [...] | --do refresh
    nfua-network --quit | --version | --help
    nfua-network --agent                           the password agent (resident; autostarted at sign-in)
    nfua-network --agent-status                    JSON: running, registered with NetworkManager, pending requests
    nfua-network --agent-stop | --agent-restart    stop it / restart it as its own systemd user unit
"""
import json
import os
import sys

from . import APP, ID, NAME, VERSION
from . import wire  # noqa: F401

PAGES = ("status", "ethernet", "wifi", "airplane", "hotspot", "vpn", "proxy", "adapters", "reset")


def keys():
    from nfua_common import cli
    return {
        "start_page": cli.Word("status", PAGES[:7], "page the main window opens on"),
        "adapters_view": cli.Word("tiles", ("tiles", "details"), "Network Connections: View > Tiles / Details"),
        "show_hidden_adapters": cli.Bool(False, "Network Connections also lists loopback and helper devices"),
        "refresh": cli.Action("read NetworkManager again"),
    }


def config_path():
    from nfua_common import paths
    return os.environ.get("NFUA_NETWORK_CONFIG") or os.path.join(paths.config_dir(ID), "settings.json")


def sock_path():
    from nfua_common import instance
    return instance.socket_path(APP)


def usage(out=sys.stderr):
    out.write(__doc__.split("\n", 2)[2])


def parse_window(args):
    """--page / --properties / --details / --import -> the request line for the window, or raise ValueError."""
    req = {"page": None, "properties": None, "details": None, "import_vpn": None}
    i = 0
    while i < len(args):
        a = args[i]
        if a in ("--page", "--properties", "--details", "--import-vpn", "--import"):
            if i + 1 >= len(args):
                raise ValueError("%s needs a value" % a)
            v = args[i + 1]
            if a == "--page" and v not in PAGES:
                raise ValueError("--page is one of: %s" % ", ".join(PAGES))
            if a in ("--import-vpn", "--import"):
                v = os.path.abspath(os.path.expanduser(v))
                req["import_vpn"] = v
            else:
                req[a[2:].replace("-", "_")] = v
            i += 2
        elif a.startswith(("--page=", "--import=", "--import-vpn=")):
            flag, v = a.split("=", 1)
            if flag == "--page":
                if v not in PAGES:
                    raise ValueError("--page is one of: %s" % ", ".join(PAGES))
                req["page"] = v
            else:
                req["import_vpn"] = os.path.abspath(os.path.expanduser(v))
            i += 1
        elif not a.startswith("-") and req["import_vpn"] is None and a.lower().endswith((".ovpn", ".conf")):
            req["import_vpn"] = os.path.abspath(os.path.expanduser(a))
            i += 1
        else:
            raise ValueError("unknown argument %r" % a)
    return req


def main(argv=None):
    args = list(sys.argv[1:] if argv is None else argv)
    if args[:1] in (["--help"], ["-h"]):
        usage(sys.stdout)
        return 0
    if args[:1] == ["--version"]:
        print("%s %s" % (NAME, VERSION))
        return 0
    if args[:1] == ["--agent"]:
        from .ui import agentui
        return agentui.main()
    if args[:1] in (["--agent-status"], ["--agent-stop"], ["--agent-restart"]):
        return agent_hooks(args[0])
    if args[:1] == ["--local-ip"]:
        from . import model, nm
        bad = [a for a in args[1:] if a != "--json"]
        if bad:
            sys.stderr.write("%s --local-ip: unknown option %r\n" % (APP, bad[0]))
            return 2
        snap = model.snapshot(nm.Client())
        ip = model.local_ip(snap) if snap["running"] else ""
        if "--json" in args[1:]:
            ifaces = model.local_ips(snap) if snap["running"] else []
            print(json.dumps({"ip": ip, "primary": ifaces[0]["iface"] if ifaces else None, "interfaces": ifaces},
                             indent=1))
        elif ip:
            print(ip)
        return 0 if ip else 1
    if args[:1] == ["--list"]:
        from . import listing, model, nm
        snap = model.snapshot(nm.Client())
        if "--json" in args[1:]:
            print(json.dumps(listing.as_json(snap), indent=1, default=str))
        else:
            print(listing.as_text(snap))
        return 0 if snap["running"] else 1
    if args[:1] == ["--plan"]:
        from . import listing, model, nm
        as_json = "--json" in args
        words = [a for a in args[1:] if a != "--json"]
        c = nm.Client()
        snap = model.snapshot(c)
        if not snap["running"]:
            sys.stderr.write("%s: %s\n" % (APP, snap["error"]))
            return 1
        try:
            p = listing.plan(c, snap, words)
        except (listing.PlanError, ValueError) as e:
            sys.stderr.write("%s --plan: %s\n" % (APP, e))
            return 2
        print(json.dumps(p, indent=1, default=str) if as_json else listing.plan_text(p))
        return 1 if p.get("refused") else 0
    from nfua_common import cli, instance
    rc = cli.run_hooks(args, APP, keys(), sock_path(), config_path(), stopped=lambda: {"windows": []},
                       running=lambda: instance.lock_pid(APP))
    if rc is not None:
        return rc
    if args[:1] == ["--quit"]:
        r = instance.ask(sock_path(), "QUIT")
        return 0 if r is not None else 1
    try:
        req = parse_window(args)
    except ValueError as e:
        sys.stderr.write("%s: %s\n" % (APP, e))
        usage()
        return 2
    line = "SHOW " + json.dumps(req)
    r = instance.deliver(sock_path(), line)
    if r is not None:
        if r == "":
            sys.stderr.write(instance.hung_text(APP) + "\n")
            return 1
        return 0
    from .ui import app
    return app.main(req)


def agent_hooks(word):
    from nfua_common import instance
    sock = instance.socket_path(APP + "-agent")
    if word == "--agent-status":
        r = instance.ask(sock, "STATUS")
        if r is None:
            print(json.dumps({"running": False, "pid": instance.lock_pid(APP + "-agent") or 0, "registered": False,
                              "pending": []}, indent=1))
            return 1
        if r == "":
            print(json.dumps({"running": True, "answering": False, "pid": instance.lock_pid(APP + "-agent") or 0},
                             indent=1))
            return 1
        print(json.dumps(json.loads(r), indent=1))
        return 0
    if word == "--agent-stop":
        r = instance.ask(sock, "QUIT")
        print("stopped" if r is not None else "not running")
        return 0
    from nfua_common import restart
    from .agent import agent_refused
    why = agent_refused()
    if why and not restart.test_file():
        sys.stderr.write("%s --agent-restart: %s\n" % (APP, why))
        return 1
    run = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "run.py")
    ok, detail = restart.restart(["/usr/bin/python3", run, "--agent"], APP + "-agent",
                                 quit=lambda: instance.ask(sock, "QUIT"),
                                 alive=lambda: instance.ask(sock, "PING") is not None,
                                 restart_on_failure=True, description="NFUA network password agent")
    print(detail)
    return 0 if ok else 1
