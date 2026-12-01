/* NFUA Overlay phase 0 probe (read-only): does NvFBC accept this GPU?
 * Creates an NvFBC handle and asks its status. Never creates a capture session, never grabs a frame.
 * Build: gcc -O1 -o nvfbc_probe nvfbc_probe.c -ldl   Run: DISPLAY=<the NVIDIA X screen> ./nvfbc_probe
 * Result on the dev PC (GeForce, driver 595 open, 2026-11-19): CreateHandle = ERR_UNSUPPORTED
 * "This hardware does not support NvFBC". No driver patch or undocumented key is ever used. */
/* Read-only NvFBC probe: create handle + get status only. No capture session, no frame. */
#include <stdio.h>
#include <stdint.h>
#include <string.h>
#include <dlfcn.h>
#define NVFBC_VERSION_MAJOR 1
#define NVFBC_VERSION_MINOR 8
#define NVFBC_VERSION ((uint32_t)(NVFBC_VERSION_MINOR | (NVFBC_VERSION_MAJOR << 8)))
#define SV(t, v) ((uint32_t)(sizeof(t) | ((v) << 16) | (NVFBC_VERSION << 24)))
typedef int NVFBCSTATUS; typedef int NVFBC_BOOL; typedef uint64_t H;
typedef struct { uint32_t dwVersion; const void *privateData; uint32_t privateDataSize;
  NVFBC_BOOL bExternallyManagedContext; void *glxCtx; void *glxFBConfig; } CREATE;
typedef struct { uint32_t x, y, w, h; } BOX;
typedef struct { uint32_t dwId; char name[128]; BOX box; } OUT;
typedef struct { uint32_t dwVersion; NVFBC_BOOL possible, capturing, canCreate; uint32_t w, h;
  NVFBC_BOOL xrandr; OUT outputs[5]; uint32_t nout; uint32_t ver; NVFBC_BOOL inModeset; } STATUS;
typedef struct { uint32_t dwVersion; } DESTROY;
typedef struct { uint32_t dwVersion;
  const char *(*err)(H); NVFBCSTATUS (*create)(H *, CREATE *); NVFBCSTATUS (*destroy)(H, DESTROY *);
  NVFBCSTATUS (*status)(H, STATUS *); void *rest[19]; } LIST;
static const char *names[] = {"SUCCESS","ERR_API_VERSION","ERR_INTERNAL","ERR_INVALID_PARAM","ERR_INVALID_PTR",
 "ERR_INVALID_HANDLE","ERR_MAX_CLIENTS","ERR_UNSUPPORTED","ERR_OUT_OF_MEMORY","ERR_BAD_REQUEST","ERR_X",
 "ERR_GLX","ERR_GL","ERR_CUDA","ERR_ENCODER","ERR_CONTEXT","ERR_MUST_RECREATE","ERR_VULKAN"};
static const char *nm(int s){ return (s>=0 && s<18)?names[s]:"?"; }
int main(void) {
  void *lib = dlopen("libnvidia-fbc.so.1", RTLD_NOW);
  if (!lib) { printf("dlopen: %s\n", dlerror()); return 2; }
  NVFBCSTATUS (*inst)(LIST *) = dlsym(lib, "NvFBCCreateInstance");
  if (!inst) { printf("no NvFBCCreateInstance\n"); return 2; }
  LIST l; memset(&l, 0, sizeof l); l.dwVersion = NVFBC_VERSION;
  NVFBCSTATUS s = inst(&l); printf("CreateInstance: %d %s (list size %zu)\n", s, nm(s), sizeof l);
  if (s) return 3;
  H h = 0; CREATE c; memset(&c, 0, sizeof c); c.dwVersion = SV(CREATE, 2);
  s = l.create(&h, &c); printf("CreateHandle: %d %s: %s\n", s, nm(s), l.err(h));
  if (s) return 4;
  STATUS st; memset(&st, 0, sizeof st); st.dwVersion = SV(STATUS, 2);
  s = l.status(h, &st); printf("GetStatus: %d %s: %s\n", s, nm(s), s ? l.err(h) : "");
  if (!s) { printf("possible=%d capturing=%d canCreate=%d screen=%ux%u xrandr=%d outputs=%u nvfbcver=0x%x inModeset=%d\n",
      st.possible, st.capturing, st.canCreate, st.w, st.h, st.xrandr, st.nout, st.ver, st.inModeset);
    for (unsigned i = 0; i < st.nout && i < 5; i++) printf("  output %u %s %ux%u+%u+%u\n", st.outputs[i].dwId,
      st.outputs[i].name, st.outputs[i].box.w, st.outputs[i].box.h, st.outputs[i].box.x, st.outputs[i].box.y); }
  DESTROY d = { SV(DESTROY, 1) }; s = l.destroy(h, &d); printf("DestroyHandle: %d %s\n", s, nm(s));
  return 0;
}
