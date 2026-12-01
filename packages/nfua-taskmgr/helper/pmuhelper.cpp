// nfua-taskmgr-gpu-pmu SLOT: the busy time of an old Intel iGPU's engines (i915 PMU) for Task Manager.
//
// Installed only by `install.py --pmu-helper` (root-owned, /usr/local/libexec/nfua-taskmgr, file
// capability cap_perfmon) on computers with an i915 GPU, because the kernel opens these system-wide
// events only with CAP_PERFMON. It opens exactly the <engine>-busy events of the i915 PMU of the card in
// SLOT (a PCI slot, checked), drops every capability, and then only answers: each line read from stdin
// gets one line of nanosecond counters. Nothing else is read from the caller; it exits at end of input.
//
//   start:   "ok rcs0 bcs0 ..."  (the engines opened)   or   "no <why>" and exit 3
//            "no capabilities not dropped" and exit 5: capset / PR_SET_NO_NEW_PRIVS failed, so it
//            stops at once (events closed) instead of answering with a raised capability
//   request: any line            ->  "<ns> <ns> ..."    (same order), or "no read" and exit 4
//
// $NFUA_GPU_ROOT (a stand-in tree, tests) is honoured only when the program runs without a raised
// capability (AT_SECURE unset): the installed copy always reads the real /sys.
#include "../src/pmu.h"
#include <cstdio>
#include <cstdlib>
#include <cstring>
#include <linux/capability.h>
#include <sys/auxv.h>
#include <sys/prctl.h>
#include <sys/syscall.h>
#include <unistd.h>

// Every capability gone (effective, permitted, inheritable) and no way to gain one again; false when
// the kernel refused either step: the caller must not go on then.
static bool dropCapabilities()
{
    __user_cap_header_struct hdr{_LINUX_CAPABILITY_VERSION_3, 0};
    __user_cap_data_struct data[2]{};
    if (syscall(SYS_capset, &hdr, data) != 0)
        return false;
    return prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) == 0;
}

int main(int argc, char **argv)
{
    setvbuf(stdout, nullptr, _IOLBF, 0);
    if (argc != 2 || !Pmu::validSlot(argv[1])) {
        printf("no usage: nfua-taskmgr-gpu-pmu <PCI slot 0000:00:02.0>\n");
        return 2;
    }
    std::string root = "/";
    if (!getauxval(AT_SECURE)) {
        const char *r = getenv("NFUA_GPU_ROOT");
        if (r && *r) {
            root = r;
            if (root.back() != '/')
                root += '/';
        }
    }
    Pmu::Events ev = Pmu::open(root, argv[1]);
    // the events are open: nothing else may use the capability. Not dropped = refuse, whatever was opened.
    if (!dropCapabilities()) {
        ev.close();
        printf("no capabilities not dropped\n");
        return 5;
    }
    if (!ev.ok()) {
        printf("no %s\n", ev.why.c_str());
        return 3;
    }
    std::string line = "ok";
    for (const std::string &n : ev.names)
        line += " " + n;
    printf("%s\n", line.c_str());
    char req[64];
    std::vector<unsigned long long> ns;
    while (fgets(req, sizeof req, stdin)) {
        if (!Pmu::read(ev, ns)) {
            printf("no read\n");
            return 4;
        }
        std::string out;
        for (size_t i = 0; i < ns.size(); ++i)
            out += (i ? " " : "") + std::to_string(ns[i]);
        printf("%s\n", out.c_str());
    }
    ev.close();
    return 0;
}
