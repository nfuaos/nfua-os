"""The stand-in account database (SB/db.json) and its mirror files SB/passwd, SB/group, SB/shadow,
shared by tests/fake_system.py (AccountsService) and the stand-in group tools the helper runs."""
import json
import os


def load(sb):
    with open(os.path.join(sb, "db.json")) as f:
        return json.load(f)


def save(sb, db):
    tmp = os.path.join(sb, "db.json.tmp")
    with open(tmp, "w") as f:
        json.dump(db, f, indent=1)
    os.replace(tmp, os.path.join(sb, "db.json"))
    with open(os.path.join(sb, "passwd"), "w") as f:
        for n, u in sorted(db["users"].items(), key=lambda kv: kv[1]["uid"]):
            f.write("%s:x:%d:%d:%s,,,:%s:%s\n" % (n, u["uid"], u["gid"], u["real_name"], u["home"], u["shell"]))
    with open(os.path.join(sb, "group"), "w") as f:
        for n, g in sorted(db["groups"].items(), key=lambda kv: kv[1]["gid"]):
            f.write("%s:x:%d:%s\n" % (n, g["gid"], ",".join(g["members"])))
    with open(os.path.join(sb, "shadow"), "w") as f:
        for n, u in sorted(db["users"].items(), key=lambda kv: kv[1]["uid"]):
            h = u.get("hash", "")
            f.write("%s:%s%s:%d:%d:%d:%d:%d::\n" % (n, "!" if u.get("locked") else "", h if h != "!" else "",
                                                     u.get("last_change", 20000), u.get("min", 0), u.get("max", 99999),
                                                     u.get("warn", 7), u.get("inactive", -1)))


TOOL = r'''#!/usr/bin/python3
# stand-in %(tool)s for the accounts helper tests (edits the stand-in database only)
import sys
sys.path.insert(0, %(tests)r)
import fakedb
sys.exit(fakedb.tool(%(sb)r, %(tool)r, sys.argv[1:]))
'''


def write_tools(sb, tests_dir):
    d = os.path.join(sb, "tools")
    os.makedirs(d, exist_ok=True)
    out = {}
    for tool in ("groupadd", "groupdel", "groupmod", "gpasswd", "chage"):
        p = os.path.join(d, tool)
        with open(p, "w") as f:
            f.write(TOOL % {"tool": tool, "tests": tests_dir, "sb": sb})
        os.chmod(p, 0o755)
        out[tool] = p
    return out


def tool(sb, name, args):
    db = load(sb)
    with open(os.path.join(sb, "tools.log"), "a") as f:
        f.write("%s %s\n" % (name, " ".join(args)))
    a = [x for x in args if x != "--"]
    if name == "groupadd":
        g = a[-1]
        if g in db["groups"]:
            print("groupadd: group '%s' already exists" % g, file=sys.stderr)
            return 9
        used = {x["gid"] for x in db["groups"].values()} | {u["gid"] for u in db["users"].values()}
        gid = 1000
        while gid in used:
            gid += 1
        db["groups"][g] = {"gid": gid, "members": []}
    elif name == "groupdel":
        if a[-1] not in db["groups"]:
            return 6
        del db["groups"][a[-1]]
    elif name == "groupmod":
        new, old = a[1], a[2]
        db["groups"][new] = db["groups"].pop(old)
    elif name == "gpasswd":
        flag, user, group = a[0], a[1], a[2]
        mem = db["groups"][group]["members"]
        if flag == "-a" and user not in mem:
            mem.append(user)
        elif flag == "-d":
            if user not in mem:
                print("gpasswd: user '%s' is not a member of '%s'" % (user, group), file=sys.stderr)
                return 3
            mem.remove(user)
    elif name == "chage":
        user = a[-1]
        db["users"][user]["last_change"] = 0 if a[1] == "0" else 20000
    save(sb, db)
    return 0


import sys  # noqa: E402
