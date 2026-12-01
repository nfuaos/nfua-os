// Wire format between Task Manager and its GPU helper process (same machine, same build).
// An answer = `count` device records (NVML order), each followed by its `nprocs` process records.
#pragma once
#include <cstdint>

constexpr uint32_t kGpuMagic = 0x47505532;   // "GPU2"

struct GpuWire {
    uint32_t magic = kGpuMagic;
    uint32_t ok = 0;                // 0 = no driver / GPU lost (helper retries by itself)
    char name[96] = {0};
    char driver[32] = {0};
    char busId[32] = {0};           // PCI slot, DRM's spelling: 0000:01:00.0
    float util3d = 0, copy = 0, enc = 0, dec = 0;
    uint64_t vramUsedKb = 0, vramTotalKb = 0;
    float tempC = 0, powerW = 0, powerLimitW = 0, fanPct = -1;
    int32_t clockGfxMHz = 0, clockMemMHz = 0, pcieGen = 0, pcieWidth = 0;
    float pcieRxKBps = 0, pcieTxKBps = 0;
    uint32_t nprocs = 0;
    uint32_t count = 1;             // device records in this answer
};
struct GpuWireProc {
    int32_t pid = 0;
    float sm = 0, enc = 0, dec = 0;
    uint64_t vramKb = 0;
    uint32_t compute = 0, pad = 0;
};
