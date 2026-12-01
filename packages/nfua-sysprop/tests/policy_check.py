"""The polkit actions file: every <allow_any> / <allow_inactive> / <allow_active> holds a value polkit knows
(a wrong one, e.g. "auth_admin_active", makes polkitd warn and fall back to "no" for that case), every action
has all three, the ids are unique and ours, every action the root helper asks for is in the file, and the
system-env-risky (loader names, H-32) asks for the password every time. A self-check feeds the checker broken copies first, so a
checker that lets everything through fails here.
# nfua-harness: exempt (reads source files only)"""
import os
import re
import sys
import xml.etree.ElementTree as ET

HERE = os.path.dirname(os.path.dirname(os.path.realpath(__file__)))
PREFIX = "io.github.nfuaos.sysprop."
HELPER = "service/spservice.py"
# polkit's implicit authorizations (polkitimplicitauthorization.c): nothing else is valid
VALID = ("no", "yes", "auth_self", "auth_self_keep", "auth_admin", "auth_admin_keep")
KINDS = ("allow_any", "allow_inactive", "allow_active")
# the intended tier where it matters: a risky /etc/environment change (session / loader / PATH names) asks for
# the password every time, a plain one may use the 5-minute cache
EXPECT = {"io.github.nfuaos.sysprop.system-env-risky": {"allow_active": "auth_admin"},
          "io.github.nfuaos.sysprop.system-env": {"allow_active": "auth_admin_keep"}}

passed = failed = 0


def check(cond, what, detail=""):
    global passed, failed
    if cond:
        passed += 1
        print("PASS %s" % what)
    else:
        failed += 1
        print("FAIL %s%s" % (what, (": %s" % detail) if detail else ""))


def problems(text, prefix=PREFIX):
    """[(action id, what is wrong)] for one .policy file's text; {} of id -> {kind: value} as the second value."""
    out, seen = [], {}
    try:
        root = ET.fromstring(text.encode())
    except ET.ParseError as e:
        return [("-", "not well-formed XML: %s" % e)], seen
    if root.tag != "policyconfig":
        out.append(("-", "the root element is <%s>, not <policyconfig>" % root.tag))
    for a in root.iter("action"):
        aid = a.get("id") or ""
        if not aid.startswith(prefix):
            out.append((aid, "id outside %s" % prefix))
        if aid in seen:
            out.append((aid, "id listed twice"))
        vals = seen.setdefault(aid, {})
        d = a.findall("defaults")
        if len(d) != 1:
            out.append((aid, "%d <defaults> elements" % len(d)))
            continue
        for kind in KINDS:
            els = d[0].findall(kind)
            if len(els) != 1:
                out.append((aid, "%d <%s> elements" % (len(els), kind)))
                continue
            v = els[0].text if els[0].text is not None else ""
            vals[kind] = v
            if v not in VALID:
                out.append((aid, "<%s>%s</%s> is not a polkit value" % (kind, v, kind)))
        for el in d[0]:
            if el.tag not in KINDS:
                out.append((aid, "unknown element <%s> in <defaults>" % el.tag))
    if not seen:
        out.append(("-", "no actions"))
    return out, seen


def helper_ids():
    with open(os.path.join(HERE, HELPER)) as f:
        text = f.read()
    assert 'A = "%s"' % PREFIX in text
    return sorted(set(PREFIX + n for n in re.findall(r'^ACTION_[A-Z_]+ = A \+ "([a-z0-9-]+)"', text, re.M)))


# ---- the checker itself catches broken copies
policies = sorted(f for f in os.listdir(os.path.join(HERE, "system")) if f.endswith(".policy"))
check(policies == ["io.github.nfuaos.sysprop.policy"], "one polkit actions file in system/", policies)
with open(os.path.join(HERE, "system", policies[0])) as f:
    good = f.read()
bad_copies = {
    "auth_admin_active": good.replace("<allow_active>auth_admin</allow_active>",
                                      "<allow_active>auth_admin_active</allow_active>", 1),
    "a value with spaces": good.replace("<allow_any>auth_admin</allow_any>", "<allow_any> auth_admin </allow_any>", 1),
    "an empty value": good.replace("<allow_inactive>auth_admin</allow_inactive>", "<allow_inactive></allow_inactive>", 1),
    "a missing allow_active": re.sub(r"\s*<allow_active>[^<]*</allow_active>", "", good, count=1),
    "an unknown element": good.replace("<allow_any>", "<allow_all>no</allow_all><allow_any>", 1),
    "a foreign id": good.replace('id="%sboot"' % PREFIX, 'id="org.example.restore"', 1),
    "broken XML": good.replace("</policyconfig>", ""),
}
for what, text in bad_copies.items():
    check(text != good and problems(text)[0], "the checker refuses %s" % what)

# ---- the real file
for name in policies:
    with open(os.path.join(HERE, "system", name)) as f:
        found, vals = problems(f.read())
    check(not found, "%s: every allow_* value is one polkit knows, each action has all three" % name, found)
    for aid, kinds in vals.items():
        for kind, v in kinds.items():
            check(v in VALID, "%s %s = %s" % (aid, kind, v))
    ids = helper_ids()
    check(len(ids) >= 8, "the helper names its actions", ids)
    for aid in ids:
        check(aid in vals, "%s (asked by the helper) is in %s" % (aid, name))
    for aid in vals:
        check(aid in ids, "%s in %s is one the helper asks for" % (aid, name))
    for aid, want in EXPECT.items():
        for kind, v in want.items():
            check(vals.get(aid, {}).get(kind) == v, "%s %s is %s (the intended tier)" % (aid, kind, v),
                  vals.get(aid, {}).get(kind))

print("%d passed, %d failed" % (passed, failed))
sys.exit(1 if failed else 0)
