/*
 * nfua-bench-core: Deterministic offline hardware microbenchmarks (NFUA-IDX v3.0).
 *
 * Benchmarks:
 *   1. cpu-single : Deterministic mixed integer/ALU/FP/bitmix loop on 1 thread.
 *   2. cpu-multi  : Same kernel scaled across all online logical CPUs with post-warmup start gate + throttle check.
 *   3. memory     : Multi-thread (up to 16T) synchronized 64B streaming triad bandwidth (GB/s)
 *                   + time-bounded Sattolo pointer chase (256 MB full / 32 MB quick, fallback on low RAM).
 *   4. storage    : Temp file in chosen dir using O_DIRECT (graceful fsync fallback),
 *                   QD8 striped sequential R/W (256 MB full w/ statvfs fallback, 4 MB quick),
 *                   QD1 4K random R/W IOPS, and QD32 16-thread 4K random R/W IOPS with time caps.
 *
 * Safety: Unlinks the temporary storage benchmark file IMMEDIATELY after open/O_DIRECT probe completes
 * so the open fd works for all I/O and even SIGKILL leaves zero orphan files on disk.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <fcntl.h>
#include <limits.h>
#include <linux/fs.h>
#include <pthread.h>
#include <sched.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/ioctl.h>
#include <sys/mman.h>
#include <sys/random.h>
#include <sys/stat.h>
#include <sys/statvfs.h>
#include <sys/types.h>
#include <time.h>
#include <unistd.h>

static char g_tmp_path[PATH_MAX];
static volatile sig_atomic_t g_tmp_active = 0;

static void cleanup_tmp_file(void) {
    if (g_tmp_active && g_tmp_path[0] != '\0') {
        unlink(g_tmp_path);
        g_tmp_active = 0;
    }
}

static void on_signal(int sig) {
    if (g_tmp_active && g_tmp_path[0] != '\0') {
        unlink(g_tmp_path);
        g_tmp_active = 0;
    }
    _exit(128 + sig);
}

static void print_json_escaped(const char *s) {
    putchar('"');
    for (; s && *s; ++s) {
        unsigned char c = (unsigned char)*s;
        if (c == '"' || c == '\\') {
            putchar('\\');
            putchar(c);
        } else if (c == '\n') {
            fputs("\\n", stdout);
        } else if (c == '\r') {
            fputs("\\r", stdout);
        } else if (c == '\t') {
            fputs("\\t", stdout);
        } else if (c < 0x20) {
            printf("\\u%04x", c);
        } else {
            putchar(c);
        }
    }
    putchar('"');
}

static double now_sec(void) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return (double)ts.tv_sec + (double)ts.tv_nsec * 1e-9;
}

static uint64_t splitmix64(uint64_t x) {
    x += 0x9e3779b97f4a7c15ULL;
    x = (x ^ (x >> 30)) * 0xbf58476d1ce4e5b9ULL;
    x = (x ^ (x >> 27)) * 0x94d049bb133111ebULL;
    return x ^ (x >> 31);
}

typedef struct {
    pthread_mutex_t mu;
    pthread_cond_t ready_cv;
    pthread_cond_t go_cv;
    int ready;
    int go;
} start_gate_t;

static void gate_init(start_gate_t *g) {
    pthread_mutex_init(&g->mu, NULL);
    pthread_cond_init(&g->ready_cv, NULL);
    pthread_cond_init(&g->go_cv, NULL);
    g->ready = 0;
    g->go = 0;
}

static void gate_destroy(start_gate_t *g) {
    pthread_cond_destroy(&g->ready_cv);
    pthread_cond_destroy(&g->go_cv);
    pthread_mutex_destroy(&g->mu);
}

static void gate_worker_sync(start_gate_t *g) {
    if (!g) {
        return;
    }
    pthread_mutex_lock(&g->mu);
    g->ready++;
    pthread_cond_signal(&g->ready_cv);
    while (!g->go) {
        pthread_cond_wait(&g->go_cv, &g->mu);
    }
    pthread_mutex_unlock(&g->mu);
}

static void gate_release(start_gate_t *g, int expected_ready, double *out_t0) {
    pthread_mutex_lock(&g->mu);
    while (g->ready < expected_ready) {
        pthread_cond_wait(&g->ready_cv, &g->mu);
    }
    if (out_t0) {
        *out_t0 = now_sec();
    }
    g->go = 1;
    pthread_cond_broadcast(&g->go_cv);
    pthread_mutex_unlock(&g->mu);
}

/* Calibrated branchless mixed integer + FP + bit-rotation compute kernel (16 logical ops/round). */
static uint64_t cpu_kernel(uint64_t seed, uint64_t rounds) {
    uint64_t a = 0x243f6a8885a308d3ULL ^ seed;
    uint64_t b = 0x13198a2e03707344ULL + seed * 3ULL;
    uint64_t c = 0xa4093822299f31d0ULL ^ (seed << 7);
    double x = 1.000001 + (double)(seed & 255) * 1e-5;
    double y = 0.999997;

    for (uint64_t i = 0; i < rounds; ++i) {
        a = (a ^ (a << 13)) + b;
        b = ((b << 19) | (b >> 45)) ^ c;
        c = (c * 0x9e3779b97f4a7c15ULL) ^ a;
        a ^= (c >> 17);
        b += (a & 0xffffU) * 0x45d9f3bULL;
        x = x * 1.0000001192092896 + y * 1e-7;
        y = y * 0.9999999403953552 + (double)(a & 15) * 1e-9;
        if ((i & 4095U) == 4095U) {
            if (x > 1.5) x -= 0.5;
            if (y < 0.85) y += 0.15;
        }
    }
    uint64_t fp_bits = 0;
    double sum = x + y;
    memcpy(&fp_bits, &sum, sizeof(fp_bits));
    return a ^ b ^ c ^ fp_bits;
}

typedef struct {
    int tid;
    double target_sec;
    uint64_t batch_rounds;
    start_gate_t *gate;
    double first_mops;
    double second_mops;
    double total_mops;
    uint64_t checksum;
} cpu_worker_arg;

static void *cpu_worker(void *arg) {
    cpu_worker_arg *w = (cpu_worker_arg *)arg;
    uint64_t acc = (uint64_t)(w->tid + 1) * 0x517cc1b727220a95ULL;
    acc ^= cpu_kernel(acc, w->batch_rounds / 2);

    /* Synchronize all worker threads right after warmup before taking t0. */
    gate_worker_sync(w->gate);

    double t0 = now_sec();
    double mid = t0 + w->target_sec * 0.5;
    double end = t0 + w->target_sec;

    uint64_t ops1 = 0, ops2 = 0;
    double t_now = t0;
    while (t_now < mid) {
        acc ^= cpu_kernel(acc + ops1, w->batch_rounds);
        ops1 += w->batch_rounds * 16ULL;
        t_now = now_sec();
    }
    double t_mid = t_now;
    while (t_now < end) {
        acc ^= cpu_kernel(acc + ops2, w->batch_rounds);
        ops2 += w->batch_rounds * 16ULL;
        t_now = now_sec();
    }
    double dt1 = (t_mid - t0) > 1e-6 ? (t_mid - t0) : 1e-6;
    double dt2 = (t_now - t_mid) > 1e-6 ? (t_now - t_mid) : 1e-6;
    double dt = (t_now - t0) > 1e-6 ? (t_now - t0) : 1e-6;

    w->first_mops = (double)ops1 / (dt1 * 1e6);
    w->second_mops = (double)ops2 / (dt2 * 1e6);
    w->total_mops = (double)(ops1 + ops2) / (dt * 1e6);
    w->checksum = acc;
    return NULL;
}

static void run_cpu_single(int quick, double *out_mops, double *out_ms, uint64_t *out_chk) {
    cpu_worker_arg w;
    memset(&w, 0, sizeof(w));
    w.tid = 0;
    w.target_sec = quick ? 0.18 : 2.0;
    w.batch_rounds = quick ? 40000ULL : 120000ULL;
    w.gate = NULL;
    double t0 = now_sec();
    cpu_worker(&w);
    *out_ms = (now_sec() - t0) * 1000.0;
    *out_mops = w.total_mops;
    *out_chk = w.checksum;
}

static int allowed_cpu_count(void) {
    cpu_set_t set;
    CPU_ZERO(&set);
    if (sched_getaffinity(0, sizeof(set), &set) == 0) {
        int cnt = CPU_COUNT(&set);
        if (cnt > 0) {
            return cnt;
        }
    }
    long n = sysconf(_SC_NPROCESSORS_ONLN);
    return (n > 0) ? (int)n : 1;
}

static void run_cpu_multi(int quick, int *out_threads, double *out_mops, double *out_first,
                          double *out_second, double *out_ms, uint64_t *out_chk) {
    int n = allowed_cpu_count();
    int threads = (n > 256) ? 256 : (n > 0 ? n : 1);
    cpu_worker_arg *args = calloc((size_t)threads, sizeof(cpu_worker_arg));
    pthread_t *tids = calloc((size_t)threads, sizeof(pthread_t));
    int *started = calloc((size_t)threads, sizeof(int));
    if (!args || !tids || !started) {
        free(args);
        free(tids);
        free(started);
        *out_threads = 1;
        *out_mops = *out_first = *out_second = *out_ms = 0.0;
        *out_chk = 0;
        return;
    }

    start_gate_t gate;
    gate_init(&gate);

    int active = 0;
    for (int i = 0; i < threads; ++i) {
        args[i].tid = i;
        args[i].target_sec = quick ? 0.18 : 2.0;
        args[i].batch_rounds = quick ? 40000ULL : 120000ULL;
        args[i].gate = &gate;
        if (pthread_create(&tids[i], NULL, cpu_worker, &args[i]) == 0) {
            started[i] = 1;
            active++;
        }
    }

    double t0 = now_sec();
    if (active > 0) {
        gate_release(&gate, active, &t0);
    } else {
        args[0].tid = 0;
        args[0].gate = NULL;
        t0 = now_sec();
        cpu_worker(&args[0]);
        active = 1;
    }

    double sum_mops = 0.0, sum_first = 0.0, sum_second = 0.0;
    uint64_t chk = 0;
    for (int i = 0; i < threads; ++i) {
        if (started[i]) {
            pthread_join(tids[i], NULL);
            sum_mops += args[i].total_mops;
            sum_first += args[i].first_mops;
            sum_second += args[i].second_mops;
            chk ^= args[i].checksum;
        }
    }
    if (active == 1 && !started[0]) {
        sum_mops = args[0].total_mops;
        sum_first = args[0].first_mops;
        sum_second = args[0].second_mops;
        chk = args[0].checksum;
    }
    *out_ms = (now_sec() - t0) * 1000.0;
    *out_threads = active;
    *out_mops = sum_mops;
    *out_first = sum_first;
    *out_second = sum_second;
    *out_chk = chk;
    gate_destroy(&gate);
    free(args);
    free(tids);
    free(started);
}

typedef struct {
    const uint64_t *a;
    const uint64_t *b;
    uint64_t *c;
    size_t start;
    size_t end;
    int passes;
    start_gate_t *gate;
    uint64_t sink;
} mem_bw_arg;

static void *mem_bw_worker(void *arg) {
    mem_bw_arg *m = (mem_bw_arg *)arg;
    uint64_t s = 0;
    size_t span = (m->end > m->start) ? (m->end - m->start) : 1;

    /* 1 warmup pass before gate so page faults & frequency ramp settle. */
    for (size_t i = m->start; i < m->end; ++i) {
        m->c[i] = m->a[i] + (m->b[i] * 3ULL);
    }
    s ^= m->c[m->start];

    gate_worker_sync(m->gate);

    for (int p = 0; p < m->passes; ++p) {
        for (size_t i = m->start; i < m->end; ++i) {
            m->c[i] = m->a[i] + (m->b[i] * 3ULL) + (uint64_t)p;
        }
        s ^= m->c[m->start + ((size_t)p * 97U) % span];
    }
    m->sink = s;
    return NULL;
}

static void run_memory(int quick, double *out_gb_s, double *out_lat_ns, int *out_buf_mb,
                       int *out_lat_mb, int *out_bw_threads, double *out_ms, uint64_t *out_chk) {
    size_t bw_mb = quick ? 16 : 64;
    size_t bw_bytes = bw_mb * 1024ULL * 1024ULL;
    size_t bw_n = bw_bytes / sizeof(uint64_t);

    void *raw_a = NULL, *raw_b = NULL, *raw_c = NULL;
    if (posix_memalign(&raw_a, 4096, bw_bytes) != 0 ||
        posix_memalign(&raw_b, 4096, bw_bytes) != 0 ||
        posix_memalign(&raw_c, 4096, bw_bytes) != 0) {
        free(raw_a);
        free(raw_b);
        free(raw_c);
        *out_gb_s = 0.0;
        *out_lat_ns = 0.0;
        *out_buf_mb = 0;
        *out_lat_mb = 0;
        *out_bw_threads = 1;
        *out_ms = 0.0;
        *out_chk = 0;
        return;
    }
    uint64_t *a = (uint64_t *)raw_a;
    uint64_t *b = (uint64_t *)raw_b;
    uint64_t *c = (uint64_t *)raw_c;
    for (size_t i = 0; i < bw_n; ++i) {
        a[i] = i ^ 0x5555555555555555ULL;
        b[i] = (i * 3ULL) + 1ULL;
        c[i] = 0ULL;
    }

    int ncpu = allowed_cpu_count();
    int bw_threads = (ncpu > 16) ? 16 : (ncpu > 0 ? ncpu : 1);
    int passes = quick ? 4 : 16;

    double t_start = now_sec();
    mem_bw_arg *args = calloc((size_t)bw_threads, sizeof(mem_bw_arg));
    pthread_t *tids = calloc((size_t)bw_threads, sizeof(pthread_t));
    int *started = calloc((size_t)bw_threads, sizeof(int));
    if (!args || !tids || !started) {
        free(args);
        free(tids);
        free(started);
        free(raw_a);
        free(raw_b);
        free(raw_c);
        *out_gb_s = 0.0;
        *out_lat_ns = 0.0;
        *out_buf_mb = 0;
        *out_lat_mb = 0;
        *out_bw_threads = 1;
        *out_ms = 0.0;
        *out_chk = 0;
        return;
    }

    start_gate_t gate;
    gate_init(&gate);

    size_t chunk = bw_n / (size_t)bw_threads;
    int active = 0;
    for (int t = 0; t < bw_threads; ++t) {
        args[t].a = a;
        args[t].b = b;
        args[t].c = c;
        args[t].start = (size_t)t * chunk;
        args[t].end = (t == bw_threads - 1) ? bw_n : (size_t)(t + 1) * chunk;
        args[t].passes = passes;
        args[t].gate = &gate;
        args[t].sink = 0;
        if (pthread_create(&tids[t], NULL, mem_bw_worker, &args[t]) == 0) {
            started[t] = 1;
            active++;
        }
    }

    double bw_t0 = now_sec();
    if (active > 0) {
        gate_release(&gate, active, &bw_t0);
    } else {
        args[0].start = 0;
        args[0].end = bw_n;
        args[0].gate = NULL;
        bw_t0 = now_sec();
        mem_bw_worker(&args[0]);
        active = 1;
    }

    uint64_t sink = 0;
    for (int t = 0; t < bw_threads; ++t) {
        if (started[t]) {
            pthread_join(tids[t], NULL);
            sink ^= args[t].sink;
        }
    }
    if (active == 1 && !started[0]) {
        sink ^= args[0].sink;
    }
    double bw_dt = now_sec() - bw_t0;
    double gb_s = (bw_dt > 1e-6) ? (((double)bw_bytes * 3.0 * (double)passes) / (bw_dt * 1e9)) : 0.0;

    gate_destroy(&gate);
    free(args);
    free(tids);
    free(started);
    free(raw_a);
    free(raw_b);
    free(raw_c);

    /* Pointer chase: Full 256 -> 160 -> 64 MB fallback; Quick 32 -> 16 MB (beats 8 MB L3). */
    const size_t full_cands[] = {256, 160, 64};
    const size_t quick_cands[] = {32, 16};
    const size_t *cands = quick ? quick_cands : full_cands;
    size_t n_cands = quick ? 2 : 3;

    size_t actual_lat_mb = 0;
    void *raw_ring = NULL;
    size_t *perm = NULL;
    size_t nodes = 0;
    size_t stride = 64 / sizeof(size_t);

    for (size_t ci = 0; ci < n_cands; ++ci) {
        size_t mb = cands[ci];
        size_t bytes = mb * 1024ULL * 1024ULL;
        size_t cand_nodes = bytes / 64;
        void *mem = NULL;
        if (posix_memalign(&mem, 2 * 1024 * 1024, bytes) == 0 && cand_nodes > 16) {
            size_t *p = malloc(cand_nodes * sizeof(size_t));
            if (p) {
                raw_ring = mem;
                perm = p;
                nodes = cand_nodes;
                actual_lat_mb = mb;
                break;
            }
            free(mem);
        }
    }

    double lat_ns = 0.0;
    if (raw_ring && perm && nodes > 16) {
        size_t lat_bytes = actual_lat_mb * 1024ULL * 1024ULL;
        madvise(raw_ring, lat_bytes, MADV_HUGEPAGE);
        size_t *ring = (size_t *)raw_ring;
        for (size_t i = 0; i < nodes; ++i) {
            perm[i] = i;
        }
        uint64_t rng = 0x123456789abcdef0ULL;
        for (size_t i = nodes - 1; i > 0; --i) {
            rng = splitmix64(rng + i);
            size_t j = (size_t)(rng % i);
            size_t t = perm[i];
            perm[i] = perm[j];
            perm[j] = t;
        }
        for (size_t i = 0; i < nodes; ++i) {
            size_t nxt = perm[(i + 1) % nodes];
            ring[perm[i] * stride] = nxt * stride;
        }
        free(perm);
        perm = NULL;

        size_t idx = 0;
        for (size_t i = 0; i < 65536; ++i) {
            idx = ring[idx];
        }
        double max_lat_sec = quick ? 0.14 : 1.0;
        double l0 = now_sec();
        uint64_t steps = 0;
        while (now_sec() - l0 < max_lat_sec) {
            for (size_t i = 0; i < 65536; ++i) {
                idx = ring[idx];
            }
            steps += 65536ULL;
            if (quick && steps >= 1500000ULL) {
                break;
            }
        }
        double ldt = now_sec() - l0;
        sink ^= idx;
        if (ldt > 1e-6 && steps > 0) {
            lat_ns = (ldt * 1e9) / (double)steps;
        }
    }
    free(perm);
    free(raw_ring);

    *out_ms = (now_sec() - t_start) * 1000.0;
    *out_gb_s = gb_s;
    *out_lat_ns = lat_ns;
    *out_lat_mb = (int)actual_lat_mb;
    *out_bw_threads = active;
    *out_buf_mb = (int)(bw_mb + actual_lat_mb);
    *out_chk = sink;
}

static void fill_incompressible(void *buf, size_t len, uint64_t seed) {
    uint64_t *p = (uint64_t *)buf;
    size_t words = len / sizeof(uint64_t);
    uint64_t rng = seed;
    for (size_t i = 0; i < words; ++i) {
        rng = splitmix64(rng + (uint64_t)i);
        p[i] = rng;
    }
    uint8_t *tail = (uint8_t *)buf + words * sizeof(uint64_t);
    for (size_t i = words * sizeof(uint64_t); i < len; ++i) {
        rng = splitmix64(rng);
        tail[i - words * sizeof(uint64_t)] = (uint8_t)(rng & 0xffU);
    }
}

static void disable_fs_compression(int fd) {
#if defined(FS_IOC_GETFLAGS) && defined(FS_IOC_SETFLAGS)
    int flags = 0;
    if (ioctl(fd, FS_IOC_GETFLAGS, &flags) != 0) {
        return;
    }
#ifdef FS_COMPR_FL
    flags &= ~FS_COMPR_FL;
#endif
    int want = flags;
#ifdef FS_NOCOMP_FL
    want |= FS_NOCOMP_FL;
#endif
#ifdef FS_NOCOW_FL
    want |= FS_NOCOW_FL;
#endif
    if (ioctl(fd, FS_IOC_SETFLAGS, &want) == 0) {
        return;
    }
#ifdef FS_NOCOMP_FL
    int nocomp = flags | FS_NOCOMP_FL;
    (void)ioctl(fd, FS_IOC_SETFLAGS, &nocomp);
#endif
#else
    (void)fd;
#endif
}

static ssize_t pwrite_full(int fd, const void *buf, size_t len, off_t off) {
    const uint8_t *p = (const uint8_t *)buf;
    size_t done = 0;
    while (done < len) {
        ssize_t n = pwrite(fd, p + done, len - done, off + (off_t)done);
        if (n < 0) {
            if (errno == EINTR) {
                continue;
            }
            return -1;
        }
        if (n == 0) {
            break;
        }
        done += (size_t)n;
    }
    return (ssize_t)done;
}

static ssize_t pread_full(int fd, void *buf, size_t len, off_t off) {
    uint8_t *p = (uint8_t *)buf;
    size_t done = 0;
    while (done < len) {
        ssize_t n = pread(fd, p + done, len - done, off + (off_t)done);
        if (n < 0) {
            if (errno == EINTR) {
                continue;
            }
            return -1;
        }
        if (n == 0) {
            break;
        }
        done += (size_t)n;
    }
    return (ssize_t)done;
}

typedef struct {
    int tid;
    int n_threads;
    int fd;
    int is_write;
    size_t num_chunks;
    size_t chunk_sz;
    void *buf;
    start_gate_t *gate;
    size_t bytes_done;
    uint64_t checksum;
    char err[128];
} seq_worker_arg;

static void *seq_worker(void *arg) {
    seq_worker_arg *w = (seq_worker_arg *)arg;
    uint64_t chk = 0;
    size_t done = 0;
    w->err[0] = '\0';

    gate_worker_sync(w->gate);

    for (size_t m = (size_t)w->tid; m < w->num_chunks; m += (size_t)w->n_threads) {
        off_t off = (off_t)(m * w->chunk_sz);
        if (w->is_write) {
            ssize_t n = pwrite_full(w->fd, w->buf, w->chunk_sz, off);
            if (n < 0) {
                snprintf(w->err, sizeof(w->err), "seq write failed (errno=%d)", errno);
                break;
            }
            done += (size_t)n;
            if ((size_t)n < w->chunk_sz) {
                snprintf(w->err, sizeof(w->err), "seq write short (%zu/%zu)", (size_t)n, w->chunk_sz);
                break;
            }
            const uint64_t *words = (const uint64_t *)w->buf;
            chk ^= words[0] ^ words[(w->chunk_sz / sizeof(uint64_t)) - 1];
        } else {
            ssize_t n = pread_full(w->fd, w->buf, w->chunk_sz, off);
            if (n < 0) {
                snprintf(w->err, sizeof(w->err), "seq read failed (errno=%d)", errno);
                break;
            }
            done += (size_t)n;
            if ((size_t)n == 0) {
                break;
            }
            const uint64_t *words = (const uint64_t *)w->buf;
            size_t nw = (size_t)n / sizeof(uint64_t);
            if (nw > 0) {
                chk ^= words[0] ^ words[nw - 1];
            }
            if ((size_t)n < w->chunk_sz) {
                break;
            }
        }
    }

    w->bytes_done = done;
    w->checksum = chk;
    return NULL;
}

typedef struct {
    int tid;
    int fd;
    int is_write;
    size_t total_blocks;
    size_t blk_sz;
    size_t max_ops;
    double cap_sec;
    void *buf;
    start_gate_t *gate;
    size_t ops_done;
    uint64_t checksum;
    char err[128];
} rand_worker_arg;

static void *rand_worker(void *arg) {
    rand_worker_arg *w = (rand_worker_arg *)arg;
    uint64_t rng = (w->is_write ? 0xa5a55a5af00dcafeULL : 0xfeedfacecafebeefULL) ^
                   ((uint64_t)(w->tid + 1) * 0x9e3779b97f4a7c15ULL);
    uint64_t chk = 0;
    size_t done = 0;
    w->err[0] = '\0';

    gate_worker_sync(w->gate);

    double t0 = now_sec();
    double deadline = t0 + w->cap_sec;
    for (size_t i = 0; i < w->max_ops; ++i) {
        if ((i & 15U) == 15U && now_sec() >= deadline) {
            break;
        }
        rng = splitmix64(rng + i);
        off_t off = (off_t)((rng % w->total_blocks) * w->blk_sz);
        if (w->is_write) {
            ssize_t pw = pwrite(w->fd, w->buf, w->blk_sz, off);
            if (pw == (ssize_t)w->blk_sz) {
                done++;
                const uint64_t *words = (const uint64_t *)w->buf;
                chk ^= words[0] ^ (uint64_t)off;
            } else {
                if (pw < 0) {
                    snprintf(w->err, sizeof(w->err), "qd32 rand write failed (errno=%d)", errno);
                } else {
                    snprintf(w->err, sizeof(w->err), "qd32 rand write short");
                }
                break;
            }
        } else {
            ssize_t pr = pread(w->fd, w->buf, w->blk_sz, off);
            if (pr == (ssize_t)w->blk_sz) {
                done++;
                const uint64_t *words = (const uint64_t *)w->buf;
                chk ^= words[0] ^ words[(w->blk_sz / sizeof(uint64_t)) - 1];
            } else if (pr < 0) {
                snprintf(w->err, sizeof(w->err), "qd32 rand read failed (errno=%d)", errno);
                break;
            } else {
                break;
            }
        }
    }

    w->ops_done = done;
    w->checksum = chk;
    return NULL;
}

static int run_qd_seq_phase(int fd, int is_write, int n_threads, size_t num_chunks, size_t chunk_sz,
                            int direct, double *out_mb_s, size_t *out_bytes,
                            uint64_t *io_chk, char *out_err, size_t err_sz) {
    if (n_threads < 1) n_threads = 1;
    if ((size_t)n_threads > num_chunks && num_chunks > 0) n_threads = (int)num_chunks;

    seq_worker_arg *args = calloc((size_t)n_threads, sizeof(seq_worker_arg));
    pthread_t *tids = calloc((size_t)n_threads, sizeof(pthread_t));
    int *started = calloc((size_t)n_threads, sizeof(int));
    if (!args || !tids || !started) {
        free(args);
        free(tids);
        free(started);
        snprintf(out_err, err_sz, "seq worker alloc failed");
        return -1;
    }

    for (int t = 0; t < n_threads; ++t) {
        if (posix_memalign(&args[t].buf, 4096, chunk_sz) != 0) {
            for (int j = 0; j < t; ++j) free(args[j].buf);
            free(args);
            free(tids);
            free(started);
            snprintf(out_err, err_sz, "seq buffer alloc failed");
            return -1;
        }
        if (is_write) {
            fill_incompressible(args[t].buf, chunk_sz, 0x9e3779b97f4a7c15ULL + (uint64_t)t * 131ULL);
        }
    }

    start_gate_t gate;
    gate_init(&gate);

    int active = 0;
    for (int t = 0; t < n_threads; ++t) {
        args[t].tid = t;
        args[t].n_threads = n_threads;
        args[t].fd = fd;
        args[t].is_write = is_write;
        args[t].num_chunks = num_chunks;
        args[t].chunk_sz = chunk_sz;
        args[t].gate = &gate;
        if (pthread_create(&tids[t], NULL, seq_worker, &args[t]) == 0) {
            started[t] = 1;
            active++;
        }
    }

    double t0 = now_sec();
    if (active > 0) {
        if (active < n_threads) {
            /* Re-index spawned workers before releasing gate so partial thread failure leaves no holes. */
            int seq_id = 0;
            for (int t = 0; t < n_threads; ++t) {
                if (started[t]) {
                    args[t].tid = seq_id++;
                    args[t].n_threads = active;
                }
            }
        }
        gate_release(&gate, active, &t0);
        for (int t = 0; t < n_threads; ++t) {
            if (started[t]) pthread_join(tids[t], NULL);
        }
    } else {
        args[0].tid = 0;
        args[0].n_threads = 1;
        args[0].gate = NULL;
        t0 = now_sec();
        seq_worker(&args[0]);
        active = 1;
    }

    if (is_write && !direct) {
        if (fsync(fd) != 0 && out_err[0] == '\0') {
            snprintf(out_err, err_sz, "fsync failed: %s", strerror(errno));
        }
    }
    double dt = now_sec() - t0;

    size_t total_done = 0;
    uint64_t chk = 0;
    for (int t = 0; t < n_threads; ++t) {
        if (started[t] || (active == 1 && !started[0] && t == 0)) {
            total_done += args[t].bytes_done;
            chk ^= args[t].checksum;
            if (args[t].err[0] != '\0' && out_err[0] == '\0') {
                snprintf(out_err, err_sz, "%s", args[t].err);
            }
        }
        free(args[t].buf);
    }

    *out_mb_s = (dt > 1e-6 && total_done > 0) ? ((double)total_done / (dt * 1024.0 * 1024.0)) : 0.0;
    *out_bytes = total_done;
    *io_chk ^= chk;

    gate_destroy(&gate);
    free(args);
    free(tids);
    free(started);
    return (out_err[0] == '\0') ? 0 : -1;
}

static int run_qd32_phase(int fd, int is_write, int n_threads, size_t total_blocks, size_t blk_sz,
                          size_t max_ops_per_thread, double cap_sec, int direct,
                          double *out_iops, uint64_t *io_chk, char *out_err, size_t err_sz) {
    rand_worker_arg *args = calloc((size_t)n_threads, sizeof(rand_worker_arg));
    pthread_t *tids = calloc((size_t)n_threads, sizeof(pthread_t));
    int *started = calloc((size_t)n_threads, sizeof(int));
    if (!args || !tids || !started) {
        free(args);
        free(tids);
        free(started);
        snprintf(out_err, err_sz, "qd32 worker alloc failed");
        return -1;
    }

    for (int t = 0; t < n_threads; ++t) {
        if (posix_memalign(&args[t].buf, 4096, blk_sz) != 0) {
            for (int j = 0; j < t; ++j) free(args[j].buf);
            free(args);
            free(tids);
            free(started);
            snprintf(out_err, err_sz, "qd32 buffer alloc failed");
            return -1;
        }
        fill_incompressible(args[t].buf, blk_sz, 0xd1b54a32d192ed03ULL + (uint64_t)t * 37ULL);
    }

    start_gate_t gate;
    gate_init(&gate);

    int active = 0;
    for (int t = 0; t < n_threads; ++t) {
        args[t].tid = t;
        args[t].fd = fd;
        args[t].is_write = is_write;
        args[t].total_blocks = total_blocks;
        args[t].blk_sz = blk_sz;
        args[t].max_ops = max_ops_per_thread;
        args[t].cap_sec = cap_sec;
        args[t].gate = &gate;
        if (pthread_create(&tids[t], NULL, rand_worker, &args[t]) == 0) {
            started[t] = 1;
            active++;
        }
    }

    double t0 = now_sec();
    if (active > 0) {
        gate_release(&gate, active, &t0);
        for (int t = 0; t < n_threads; ++t) {
            if (started[t]) pthread_join(tids[t], NULL);
        }
    } else {
        args[0].tid = 0;
        args[0].gate = NULL;
        t0 = now_sec();
        rand_worker(&args[0]);
        active = 1;
    }

    if (is_write && !direct && out_err[0] == '\0') {
        if (fdatasync(fd) != 0) {
            snprintf(out_err, err_sz, "qd32 fdatasync failed: %s", strerror(errno));
        }
    }
    double dt = now_sec() - t0;

    size_t ops_done = 0;
    uint64_t chk = 0;
    for (int t = 0; t < n_threads; ++t) {
        if (started[t] || (active == 1 && !started[0] && t == 0)) {
            ops_done += args[t].ops_done;
            chk ^= args[t].checksum;
            if (args[t].err[0] != '\0' && out_err[0] == '\0') {
                snprintf(out_err, err_sz, "%s", args[t].err);
            }
        }
        free(args[t].buf);
    }

    *out_iops = (dt > 1e-6 && ops_done > 0) ? ((double)ops_done / dt) : 0.0;
    *io_chk ^= chk;

    gate_destroy(&gate);
    free(args);
    free(tids);
    free(started);
    return (out_err[0] == '\0') ? 0 : -1;
}

static size_t pick_storage_file_mb(int quick, const char *dir) {
    if (quick) {
        return 4;
    }
    size_t file_mb = 256;
    struct statvfs sv;
    if (statvfs(dir, &sv) == 0) {
        uint64_t bsz = sv.f_frsize ? (uint64_t)sv.f_frsize : (uint64_t)sv.f_bsize;
        uint64_t avail_mb = (bsz * (uint64_t)sv.f_bavail) / (1024ULL * 1024ULL);
        if (avail_mb < 128ULL) {
            file_mb = 16;
        } else if (avail_mb < 512ULL) {
            file_mb = 64;
        }
    }
    return file_mb;
}

static int fill_unique_tmp_path(const char *dir, char *buf, size_t buf_sz, uint64_t seq) {
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    uint64_t rnd = 0;
    if (getrandom(&rnd, sizeof(rnd), GRND_NONBLOCK) != (ssize_t)sizeof(rnd)) {
        rnd = 0;
    }
    uint64_t tag = splitmix64(
        rnd ^ ((uint64_t)getpid() << 32) ^ (uint64_t)ts.tv_nsec ^ ((uint64_t)ts.tv_sec << 16) ^ seq
    );
    int sn = snprintf(buf, buf_sz, "%s/.nfua-bench-%ld-%016llx.tmp",
                      dir, (long)getpid(), (unsigned long long)tag);
    return (sn > 0 && (size_t)sn < buf_sz) ? 0 : -1;
}

static int open_unique_tmp_file(const char *dir, int direct, int *out_err_no,
                                char *out_err, size_t err_sz) {
    static uint64_t s_seq = 0;
    int flags = O_CREAT | O_EXCL | O_NOFOLLOW | O_RDWR | (direct ? O_DIRECT : 0);
    for (int attempt = 0; attempt < 16; ++attempt) {
        g_tmp_active = 0;
        if (fill_unique_tmp_path(dir, g_tmp_path, sizeof(g_tmp_path), ++s_seq) != 0) {
            g_tmp_path[0] = '\0';
            if (out_err_no) {
                *out_err_no = ENAMETOOLONG;
            }
            snprintf(out_err, err_sz, "target path too long");
            return -1;
        }
        int fd = open(g_tmp_path, flags, 0600);
        if (fd >= 0) {
            g_tmp_active = 1;
            return fd;
        }
        int e = errno;
        if (e == EEXIST) {
            continue;
        }
        g_tmp_path[0] = '\0';
        if (out_err_no) {
            *out_err_no = e;
        }
        snprintf(out_err, err_sz, "open failed: %s", strerror(e));
        return -1;
    }
    g_tmp_path[0] = '\0';
    if (out_err_no) {
        *out_err_no = EEXIST;
    }
    snprintf(out_err, err_sz, "open failed: could not allocate unique temp file");
    return -1;
}

static void run_storage(int quick, const char *dir, double *out_seq_w, double *out_seq_r,
                        double *out_qd1_r_iops, double *out_qd1_w_iops,
                        double *out_qd32_r_iops, double *out_qd32_w_iops,
                        int *out_direct, int *out_mb, double *out_ms,
                        uint64_t *out_chk, char *out_err, size_t err_sz) {
    size_t file_mb = pick_storage_file_mb(quick, dir);
    size_t chunk_sz = 1024ULL * 1024ULL;
    size_t blk_sz = 4096ULL;
    out_err[0] = '\0';
    *out_chk = 0;

    void *blk_buf = NULL;
    if (posix_memalign(&blk_buf, 4096, blk_sz) != 0) {
        snprintf(out_err, err_sz, "memory allocation failed");
        return;
    }
    fill_incompressible(blk_buf, blk_sz, 0xd1b54a32d192ed03ULL);

    int direct = 1;
    int open_err = 0;
    int fd = open_unique_tmp_file(dir, 1, &open_err, out_err, err_sz);
    if (fd < 0) {
        if (open_err == EINVAL || open_err == EOPNOTSUPP || open_err == ENOTSUP) {
            direct = 0;
            out_err[0] = '\0';
            fd = open_unique_tmp_file(dir, 0, &open_err, out_err, err_sz);
        }
        if (fd < 0) {
            free(blk_buf);
            return;
        }
    }
    disable_fs_compression(fd);

    if (direct) {
        ssize_t pw = pwrite(fd, blk_buf, blk_sz, 0);
        if (pw < 0) {
            int e = errno;
            if (e == EINVAL || e == EOPNOTSUPP || e == ENOTSUP) {
                close(fd);
                cleanup_tmp_file();
                direct = 0;
                fd = open_unique_tmp_file(dir, 0, &open_err, out_err, err_sz);
                if (fd < 0) {
                    free(blk_buf);
                    return;
                }
                disable_fs_compression(fd);
            } else {
                close(fd);
                cleanup_tmp_file();
                snprintf(out_err, err_sz, "write probe failed: %s", strerror(e));
                free(blk_buf);
                return;
            }
        } else if (pw != (ssize_t)blk_sz) {
            close(fd);
            cleanup_tmp_file();
            snprintf(out_err, err_sz, "short write probe");
            free(blk_buf);
            return;
        }
    }

    /* Unlink immediately while fd remains open: even SIGKILL leaves zero orphan temp files. */
    unlink(g_tmp_path);
    g_tmp_active = 0;

    /* Preallocate extents untimed so sequential write measures I/O rather than extent allocation. */
    (void)posix_fallocate(fd, 0, (off_t)(file_mb * chunk_sz));

    double t_all = now_sec();
    uint64_t chk = 0;
    size_t written = 0;
    int seq_threads = quick ? 1 : 8;

    run_qd_seq_phase(fd, 1, seq_threads, file_mb, chunk_sz, direct,
                     out_seq_w, &written, &chk, out_err, err_sz);

    if (out_err[0] != '\0' || written < blk_sz) {
        close(fd);
        free(blk_buf);
        *out_direct = direct;
        *out_mb = (int)(written / chunk_sz);
        *out_ms = (now_sec() - t_all) * 1000.0;
        *out_chk = chk;
        return;
    }

    size_t total_bytes = written;
    size_t total_blocks = total_bytes / blk_sz;
    size_t written_chunks = written / chunk_sz;

    /* Drop any page-cache pages unconditionally before reads. */
    posix_fadvise(fd, 0, (off_t)total_bytes, POSIX_FADV_DONTNEED);
    size_t rd_total = 0;
    if (written_chunks > 0) {
        run_qd_seq_phase(fd, 0, seq_threads, written_chunks, chunk_sz, direct,
                         out_seq_r, &rd_total, &chk, out_err, err_sz);
    }

    if (out_err[0] == '\0' && total_blocks > 0) {
        posix_fadvise(fd, 0, (off_t)total_bytes, POSIX_FADV_DONTNEED);
        if (!direct) {
            posix_fadvise(fd, 0, (off_t)total_bytes, POSIX_FADV_RANDOM);
        }

        /* QD1 4K Random Read */
        size_t r_ops = quick ? 512 : 4096;
        double qd1_cap = quick ? 0.25 : 1.5;
        uint64_t rng = 0xfeedfacecafebeefULL;
        double trr0 = now_sec();
        double trr_deadline = trr0 + qd1_cap;
        size_t r_done = 0;
        for (size_t i = 0; i < r_ops; ++i) {
            if (i >= 16 && (i & 15U) == 0U && now_sec() >= trr_deadline) {
                break;
            }
            rng = splitmix64(rng + i);
            off_t off = (off_t)((rng % total_blocks) * blk_sz);
            ssize_t pr = pread(fd, blk_buf, blk_sz, off);
            if (pr == (ssize_t)blk_sz) {
                r_done++;
                const uint64_t *words = (const uint64_t *)blk_buf;
                chk ^= words[0];
            } else if (pr < 0) {
                snprintf(out_err, err_sz, "rand read failed: %s", strerror(errno));
                break;
            }
        }
        double trr_dt = now_sec() - trr0;
        *out_qd1_r_iops = (trr_dt > 1e-6 && r_done > 0) ? ((double)r_done / trr_dt) : 0.0;

        /* QD1 4K Random Write */
        if (out_err[0] == '\0') {
            size_t w_ops = quick ? 128 : 512;
            double trw0 = now_sec();
            double trw_deadline = trw0 + qd1_cap;
            size_t w_done = 0;
            for (size_t i = 0; i < w_ops; ++i) {
                if (i >= 16 && (i & 15U) == 0U && now_sec() >= trw_deadline) {
                    break;
                }
                rng = splitmix64(rng + i + 77ULL);
                off_t off = (off_t)((rng % total_blocks) * blk_sz);
                ssize_t pw = pwrite(fd, blk_buf, blk_sz, off);
                if (pw == (ssize_t)blk_sz) {
                    w_done++;
                    chk ^= (uint64_t)off;
                } else {
                    if (pw < 0) {
                        snprintf(out_err, err_sz, "rand write failed: %s", strerror(errno));
                    } else {
                        snprintf(out_err, err_sz, "rand write short");
                    }
                    break;
                }
            }
            if (!direct && out_err[0] == '\0') {
                if (fdatasync(fd) != 0) {
                    snprintf(out_err, err_sz, "fdatasync failed: %s", strerror(errno));
                }
            }
            double trw_dt = now_sec() - trw0;
            *out_qd1_w_iops = (trw_dt > 1e-6 && w_done > 0) ? ((double)w_done / trw_dt) : 0.0;
        }

        /* QD32 4K Random Read & Write (16 threads Full / 4 threads Quick; 1.2s / 0.15s cap) */
        if (out_err[0] == '\0') {
            int qd32_threads = quick ? 4 : 16;
            double qd32_cap = quick ? 0.15 : 1.2;
            posix_fadvise(fd, 0, (off_t)total_bytes, POSIX_FADV_DONTNEED);
            run_qd32_phase(fd, 0, qd32_threads, total_blocks, blk_sz,
                           quick ? 1024 : 8192, qd32_cap, direct,
                           out_qd32_r_iops, &chk, out_err, err_sz);
        }
        if (out_err[0] == '\0') {
            int qd32_threads = quick ? 4 : 16;
            double qd32_cap = quick ? 0.15 : 1.2;
            run_qd32_phase(fd, 1, qd32_threads, total_blocks, blk_sz,
                           quick ? 256 : 2048, qd32_cap, direct,
                           out_qd32_w_iops, &chk, out_err, err_sz);
        }
    }

    close(fd);
    free(blk_buf);

    *out_direct = direct;
    *out_mb = (int)(written / chunk_sz);
    *out_ms = (now_sec() - t_all) * 1000.0;
    *out_chk = chk;
}

int main(int argc, char **argv) {
    int quick = 0;
    const char *mode = "all";
    const char *mount_dir = "/tmp";

    for (int i = 1; i < argc; ++i) {
        if (strcmp(argv[i], "--quick") == 0) {
            quick = 1;
        } else if (strcmp(argv[i], "--mode") == 0 && i + 1 < argc) {
            mode = argv[++i];
        } else if (strcmp(argv[i], "--mount") == 0 && i + 1 < argc) {
            mount_dir = argv[++i];
        }
    }

    atexit(cleanup_tmp_file);
    struct sigaction sa;
    memset(&sa, 0, sizeof(sa));
    sa.sa_handler = on_signal;
    sigemptyset(&sa.sa_mask);
    sigaction(SIGINT, &sa, NULL);
    sigaction(SIGTERM, &sa, NULL);
    sigaction(SIGHUP, &sa, NULL);

    int do_all = (strcmp(mode, "all") == 0);
    if (!do_all &&
        strcmp(mode, "cpu-single") != 0 &&
        strcmp(mode, "cpu-multi") != 0 &&
        strcmp(mode, "memory") != 0 &&
        strcmp(mode, "storage") != 0) {
        fprintf(stderr, "nfua-bench-core: unknown mode '%s'\n", mode);
        return 2;
    }

    int allowed_cpus = allowed_cpu_count();
    int qd32_threads = quick ? 4 : 16;

    double s_mops = 0, s_ms = 0;
    uint64_t s_chk = 0;
    if (do_all || strcmp(mode, "cpu-single") == 0) {
        run_cpu_single(quick, &s_mops, &s_ms, &s_chk);
    }

    int m_threads = 1;
    double m_mops = 0, m_first = 0, m_second = 0, m_ms = 0;
    uint64_t m_chk = 0;
    if (do_all || strcmp(mode, "cpu-multi") == 0) {
        run_cpu_multi(quick, &m_threads, &m_mops, &m_first, &m_second, &m_ms, &m_chk);
    }

    double mem_gb_s = 0, mem_lat_ns = 0, mem_ms = 0;
    int mem_buf_mb = 0, mem_lat_mb = 0, mem_bw_threads = 1;
    uint64_t mem_chk = 0;
    if (do_all || strcmp(mode, "memory") == 0) {
        run_memory(quick, &mem_gb_s, &mem_lat_ns, &mem_buf_mb, &mem_lat_mb, &mem_bw_threads, &mem_ms, &mem_chk);
    }

    double st_sw = 0, st_sr = 0, st_qd1_r = 0, st_qd1_w = 0, st_qd32_r = 0, st_qd32_w = 0, st_ms = 0;
    int st_direct = 0, st_mb = 0;
    uint64_t st_chk = 0;
    char st_err[256];
    st_err[0] = '\0';
    if (do_all || strcmp(mode, "storage") == 0) {
        run_storage(quick, mount_dir, &st_sw, &st_sr, &st_qd1_r, &st_qd1_w,
                    &st_qd32_r, &st_qd32_w, &st_direct, &st_mb, &st_ms, &st_chk, st_err, sizeof(st_err));
    }

    double scaling = (s_mops > 1e-6) ? (m_mops / s_mops) : 1.0;
    double throttle_pct = (m_first > 1e-6) ? (((m_first - m_second) / m_first) * 100.0) : 0.0;

    printf("{\n");
    printf("  \"cpu_single\": {\"mops\": %.3f, \"elapsed_ms\": %.2f, \"checksum\": \"%llu\"},\n",
           s_mops, s_ms, (unsigned long long)s_chk);
    printf("  \"cpu_multi\": {\"threads\": %d, \"allowed_cpus\": %d, \"mops\": %.3f, \"scaling\": %.3f, "
           "\"first_half_mops\": %.3f, \"second_half_mops\": %.3f, \"throttle_pct\": %.2f, "
           "\"elapsed_ms\": %.2f, \"checksum\": \"%llu\"},\n",
           m_threads, allowed_cpus, m_mops, scaling, m_first, m_second, throttle_pct, m_ms, (unsigned long long)m_chk);
    printf("  \"memory\": {\"bandwidth_gb_s\": %.3f, \"latency_ns\": %.2f, \"buffer_mb\": %d, "
           "\"lat_mb\": %d, \"bw_threads\": %d, \"elapsed_ms\": %.2f, \"checksum\": \"%llu\"},\n",
           mem_gb_s, mem_lat_ns, mem_buf_mb, mem_lat_mb, mem_bw_threads, mem_ms, (unsigned long long)mem_chk);
    printf("  \"storage\": {\"seq_write_mb_s\": %.2f, \"seq_read_mb_s\": %.2f, "
           "\"qd1_rand_read_iops\": %.1f, \"qd1_rand_write_iops\": %.1f, "
           "\"qd32_rand_read_iops\": %.1f, \"qd32_rand_write_iops\": %.1f, "
           "\"qd32_threads\": %d, "
           "\"rand_read_iops\": %.1f, \"rand_write_iops\": %.1f, "
           "\"direct_io\": %s, \"file_mb\": %d, \"elapsed_ms\": %.2f, \"checksum\": \"%llu\", \"error\": ",
           st_sw, st_sr, st_qd1_r, st_qd1_w, st_qd32_r, st_qd32_w, qd32_threads, st_qd1_r, st_qd1_w,
           st_direct ? "true" : "false", st_mb, st_ms, (unsigned long long)st_chk);
    print_json_escaped(st_err);
    printf("}\n}\n");
    return 0;
}
