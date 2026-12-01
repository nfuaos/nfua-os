// A stand-in NVML for the tests (loaded by nfua-taskmgr-gpu through NFUA_TASKMGR_TEST_NVML, only
// with NFUA_TASKMGR_TEST=1). Its devices come from the text file $TM_FAKE_NVML, read again
// whenever it changes:
//   driver 595.10
//   dev bus=0000:01:00.0 name=NVIDIA_GeForce_RTX_4060_Laptop_GPU util=37 mem=12 enc=0 dec=5 used=1024 total=8192
//       temp=55 power=40 limit=80 fan=30 gfx=1500 memclk=8000 gen=4 width=8        (MiB, W, %, MHz; one line)
//   proc dev=0 pid=123 vram=300 sm=40 enc=0 dec=0 compute=0
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>

typedef struct { unsigned gpu, memory; } Util;
typedef struct { unsigned long long total, free, used; } Mem;
typedef struct { unsigned pid; unsigned long long usedGpuMemory; unsigned gpuInstanceId, computeInstanceId; } ProcInfo;
typedef struct { unsigned pid; unsigned long long timeStamp; unsigned smUtil, memUtil, encUtil, decUtil; } ProcUtil;
typedef struct { char busIdLegacy[16]; unsigned domain, bus, device, pciDeviceId, pciSubSystemId; char busId[32]; } Pci;

typedef struct { char name[96], bus[32]; unsigned util, mem, enc, dec, temp, fan, gfx, memclk, gen, width; double used, total, power, limit; } Dev;
typedef struct { int dev; unsigned pid, sm, enc, dec, compute; double vram; } Proc;

static Dev devs[8];
static Proc procs[64];
static int ndev, nproc;
static char driver[32] = "595.10";
static time_t loadedAt;
static long loadedNs;

static double field(const char *line, const char *key, double dflt)
{
    char k[40];
    snprintf(k, sizeof k, " %s=", key);
    const char *p = strstr(line, k);
    return p ? atof(p + strlen(k)) : dflt;
}
static void text(const char *line, const char *key, char *out, size_t size)
{
    char k[40];
    snprintf(k, sizeof k, " %s=", key);
    const char *p = strstr(line, k);
    if (!p)
        return;
    p += strlen(k);
    size_t i = 0;
    for (; p[i] && p[i] != ' ' && p[i] != '\n' && i + 1 < size; ++i)
        out[i] = p[i] == '_' ? ' ' : p[i];
    out[i] = 0;
}
static void load(void)
{
    const char *path = getenv("TM_FAKE_NVML");
    struct stat st;
    if (!path || stat(path, &st) != 0)
        return;
    if (st.st_mtim.tv_sec == loadedAt && st.st_mtim.tv_nsec == loadedNs && ndev)
        return;
    loadedAt = st.st_mtim.tv_sec;
    loadedNs = st.st_mtim.tv_nsec;
    FILE *f = fopen(path, "r");
    if (!f)
        return;
    ndev = nproc = 0;
    char line[1024];
    while (fgets(line, sizeof line, f)) {
        if (strncmp(line, "driver ", 7) == 0) {
            snprintf(driver, sizeof driver, "%.31s", line + 7);
            driver[strcspn(driver, "\n")] = 0;
        } else if (strncmp(line, "dev ", 4) == 0 && ndev < 8) {
            Dev *d = &devs[ndev++];
            memset(d, 0, sizeof *d);
            strcpy(d->name, "NVIDIA stand-in");
            text(line, "name", d->name, sizeof d->name);
            text(line, "bus", d->bus, sizeof d->bus);
            d->util = (unsigned)field(line, "util", 0);
            d->mem = (unsigned)field(line, "mem", 0);
            d->enc = (unsigned)field(line, "enc", 0);
            d->dec = (unsigned)field(line, "dec", 0);
            d->used = field(line, "used", 0);
            d->total = field(line, "total", 8192);
            d->temp = (unsigned)field(line, "temp", 50);
            d->power = field(line, "power", 30);
            d->limit = field(line, "limit", 100);
            d->fan = (unsigned)field(line, "fan", 30);
            d->gfx = (unsigned)field(line, "gfx", 1500);
            d->memclk = (unsigned)field(line, "memclk", 8000);
            d->gen = (unsigned)field(line, "gen", 4);
            d->width = (unsigned)field(line, "width", 16);
        } else if (strncmp(line, "proc ", 5) == 0 && nproc < 64) {
            Proc *p = &procs[nproc++];
            p->dev = (int)field(line, "dev", 0);
            p->pid = (unsigned)field(line, "pid", 0);
            p->vram = field(line, "vram", 0);
            p->sm = (unsigned)field(line, "sm", 0);
            p->enc = (unsigned)field(line, "enc", 0);
            p->dec = (unsigned)field(line, "dec", 0);
            p->compute = (unsigned)field(line, "compute", 0);
        }
    }
    fclose(f);
}
// Every call that would reach the GPU is noted in $TM_FAKE_NVML_LOG (when set): one line per call,
// so a test proves NVML was not asked at all while a GPU sleeps.
static void note(const char *call)
{
    const char *path = getenv("TM_FAKE_NVML_LOG");
    FILE *f = path ? fopen(path, "a") : NULL;
    if (f) {
        fprintf(f, "%s\n", call);
        fclose(f);
    }
}
static Dev *D(void *h) { return (Dev *)h; }
static int idx(void *h) { return (int)(D(h) - devs); }

int nvmlInit_v2(void) { note("init"); loadedAt = 0; load(); return ndev ? 0 : 999; }
int nvmlShutdown(void) { return 0; }
int nvmlDeviceGetCount_v2(unsigned *n) { load(); *n = (unsigned)ndev; return 0; }
int nvmlDeviceGetHandleByIndex_v2(unsigned i, void **h) { if ((int)i >= ndev) return 2; *h = &devs[i]; return 0; }
int nvmlDeviceGetName(void *h, char *out, unsigned size) { snprintf(out, size, "%s", D(h)->name); return 0; }
int nvmlSystemGetDriverVersion(char *out, unsigned size) { snprintf(out, size, "%s", driver); return 0; }
int nvmlDeviceGetUtilizationRates(void *h, Util *u) { note("util"); load(); u->gpu = D(h)->util; u->memory = D(h)->mem; return 0; }
int nvmlDeviceGetMemoryInfo(void *h, Mem *m)
{
    m->total = (unsigned long long)(D(h)->total * 1048576);
    m->used = (unsigned long long)(D(h)->used * 1048576);
    m->free = m->total - m->used;
    return 0;
}
int nvmlDeviceGetEncoderUtilization(void *h, unsigned *v, unsigned *p) { *v = D(h)->enc; *p = 1000; return 0; }
int nvmlDeviceGetDecoderUtilization(void *h, unsigned *v, unsigned *p) { *v = D(h)->dec; *p = 1000; return 0; }
int nvmlDeviceGetTemperature(void *h, int s, unsigned *v) { (void)s; *v = D(h)->temp; return 0; }
int nvmlDeviceGetPowerUsage(void *h, unsigned *v) { *v = (unsigned)(D(h)->power * 1000); return 0; }
int nvmlDeviceGetEnforcedPowerLimit(void *h, unsigned *v) { *v = (unsigned)(D(h)->limit * 1000); return 0; }
int nvmlDeviceGetFanSpeed(void *h, unsigned *v) { *v = D(h)->fan; return 0; }
int nvmlDeviceGetClockInfo(void *h, int c, unsigned *v) { *v = c == 0 ? D(h)->gfx : D(h)->memclk; return 0; }
int nvmlDeviceGetCurrPcieLinkGeneration(void *h, unsigned *v) { *v = D(h)->gen; return 0; }
int nvmlDeviceGetCurrPcieLinkWidth(void *h, unsigned *v) { *v = D(h)->width; return 0; }
int nvmlDeviceGetPcieThroughput(void *h, int c, unsigned *v) { (void)h; *v = c ? 2048 : 1024; return 0; }
int nvmlDeviceGetPciInfo_v3(void *h, Pci *p)
{
    memset(p, 0, sizeof *p);
    unsigned dom = 0, bus = 0, dev = 0, fn = 0;
    sscanf(D(h)->bus, "%x:%x:%x.%x", &dom, &bus, &dev, &fn);
    p->domain = dom;
    p->bus = bus;
    p->device = dev;
    snprintf(p->busId, sizeof p->busId, "%08X:%02X:%02X.%X", dom, bus, dev, fn);   // NVML's spelling
    return 0;
}
static int list(void *h, unsigned *n, ProcInfo *out, int compute)
{
    unsigned k = 0;
    for (int i = 0; i < nproc; ++i)
        if (procs[i].dev == idx(h) && (!compute || procs[i].compute) && k < *n) {
            out[k].pid = procs[i].pid;
            out[k].usedGpuMemory = (unsigned long long)(procs[i].vram * 1048576);
            ++k;
        }
    *n = k;
    return 0;
}
int nvmlDeviceGetGraphicsRunningProcesses_v3(void *h, unsigned *n, ProcInfo *out) { return list(h, n, out, 0); }
int nvmlDeviceGetComputeRunningProcesses_v3(void *h, unsigned *n, ProcInfo *out) { return list(h, n, out, 1); }
int nvmlDeviceGetProcessUtilization(void *h, ProcUtil *out, unsigned *n, unsigned long long since)
{
    (void)since;
    struct timespec ts;
    clock_gettime(CLOCK_REALTIME, &ts);
    unsigned k = 0;
    for (int i = 0; i < nproc; ++i)
        if (procs[i].dev == idx(h) && k < *n) {
            out[k].pid = procs[i].pid;
            out[k].timeStamp = (unsigned long long)ts.tv_sec * 1000000ULL + (unsigned long long)ts.tv_nsec / 1000;
            out[k].smUtil = procs[i].sm;
            out[k].memUtil = 0;
            out[k].encUtil = procs[i].enc;
            out[k].decUtil = procs[i].dec;
            ++k;
        }
    *n = k;
    return 0;
}
