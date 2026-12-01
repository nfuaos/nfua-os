/* evtread: streams systemd journal entries to the Event Viewer as columnar binary blocks.
 *
 *   evtread [--flags N] [--file PATH]... [--boot ID] [--exclude FIELD=VALUE]...
 *           [--follow] [--first N] [--block N] [--since USEC] [--until USEC] [MATCH | +]...
 *
 * MATCH is FIELD=VALUE like journalctl; "+" starts an OR term.  Entries are read newest first.
 * With --follow, entries logged after the start are streamed afterwards as live blocks.
 *
 * Output records (little endian): u8 kind, u8[3] 0, u32 count, u32 nbytes, payload[nbytes]
 *   'S'  string definition: payload = u32 id, then the bytes (count = 0)
 *   'H'  history block of count rows, 'L' live block, payload (n = count):
 *          i64 realtime[n]  u32 source[n]  u32 uid[n]  u32 msgoff[n+1]
 *          u16 eventid[n]   u8 prio[n]     u8 cat[n]   u8 flags[n]   message bytes
 *   'E'  end of history (count = rows sent)
 *   'X'  error text
 * Built without the systemd headers (no libsystemd-dev): the few sd_journal calls are declared here.
 */
#define _GNU_SOURCE
#include <ctype.h>
#include <errno.h>
#include <signal.h>
#include <stdint.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <time.h>
#include <unistd.h>

typedef struct sd_journal sd_journal;
int sd_journal_open(sd_journal **ret, int flags);
int sd_journal_open_files(sd_journal **ret, const char **paths, int flags);
int sd_journal_previous(sd_journal *j);
int sd_journal_next(sd_journal *j);
int sd_journal_seek_tail(sd_journal *j);
int sd_journal_seek_head(sd_journal *j);
int sd_journal_seek_realtime_usec(sd_journal *j, uint64_t usec);
int sd_journal_seek_cursor(sd_journal *j, const char *cursor);
int sd_journal_test_cursor(sd_journal *j, const char *cursor);
int sd_journal_get_cursor(sd_journal *j, char **cursor);
int sd_journal_query_unique(sd_journal *j, const char *field);
int sd_journal_enumerate_available_unique(sd_journal *j, const void **data, size_t *l);
int sd_journal_get_seqnum(sd_journal *j, uint64_t *ret_seqnum, unsigned char ret_seqnum_id[16]);
int sd_journal_enumerate_available_data(sd_journal *j, const void **data, size_t *l);
void sd_journal_restart_data(sd_journal *j);
int sd_journal_get_realtime_usec(sd_journal *j, uint64_t *ret);
int sd_journal_set_data_threshold(sd_journal *j, size_t sz);
int sd_journal_add_match(sd_journal *j, const void *data, size_t size);
int sd_journal_add_disjunction(sd_journal *j);
int sd_journal_wait(sd_journal *j, uint64_t timeout_usec);
void sd_journal_close(sd_journal *j);

#define MSG_CAP 65536          /* = the journal's default data threshold */
#define TEMPLATE_CAP 256       /* bytes of the message that make up its event-ID template */

/* ---------- output ---------- */
static void out_all(const void *p, size_t n) {
    const char *c = p;
    while (n) {
        ssize_t w = write(1, c, n);
        if (w < 0) {
            if (errno == EINTR) continue;
            exit(0);                     /* reader went away */
        }
        c += w; n -= (size_t)w;
    }
}

static void out_record(char kind, uint32_t count, const void *payload, uint32_t nbytes) {
    unsigned char h[12] = {(unsigned char)kind, 0, 0, 0};
    memcpy(h + 4, &count, 4);
    memcpy(h + 8, &nbytes, 4);
    out_all(h, 12);
    if (nbytes) out_all(payload, nbytes);
}

static void fail(const char *what, int r) {
    char buf[256];
    int n = snprintf(buf, sizeof buf, "%s: %s", what, strerror(r < 0 ? -r : r));
    out_record('X', 0, buf, (uint32_t)n);
    exit(1);
}

/* ---------- interned strings (sources, user names are resolved in Python from uid) ---------- */
typedef struct { char *s; uint32_t len, hash, id; } Str;
static Str *tab; static uint32_t tabcap = 0, tabn = 0;

static uint32_t fnv(const void *p, size_t n, uint32_t h) {
    const unsigned char *c = p;
    for (size_t i = 0; i < n; i++) { h ^= c[i]; h *= 16777619u; }
    return h;
}

static uint32_t intern(const char *s, size_t n) {
    uint32_t h = fnv(s, n, 2166136261u);
    if (tabn * 2 >= tabcap) {
        uint32_t nc = tabcap ? tabcap * 2 : 1024;
        Str *nt = calloc(nc, sizeof(Str));
        for (uint32_t i = 0; i < tabcap; i++)
            if (tab[i].s) {
                uint32_t k = tab[i].hash & (nc - 1);
                while (nt[k].s) k = (k + 1) & (nc - 1);
                nt[k] = tab[i];
            }
        free(tab); tab = nt; tabcap = nc;
    }
    uint32_t k = h & (tabcap - 1);
    while (tab[k].s) {
        if (tab[k].hash == h && tab[k].len == n && !memcmp(tab[k].s, s, n)) return tab[k].id;
        k = (k + 1) & (tabcap - 1);
    }
    tab[k].s = malloc(n + 1); memcpy(tab[k].s, s, n); tab[k].s[n] = 0;
    tab[k].len = (uint32_t)n; tab[k].hash = h; tab[k].id = tabn++;
    /* announce it before any block that uses it */
    char *buf = malloc(n + 4);
    memcpy(buf, &tab[k].id, 4); memcpy(buf + 4, s, n);
    out_record('S', 0, buf, (uint32_t)(n + 4));
    free(buf);
    return tab[k].id;
}

/* ---------- event IDs: the journal MESSAGE_ID, else source + message template ---------- */
static int isword(unsigned char c) {
    return (c >= '0' && c <= '9') || (c >= 'a' && c <= 'z') || (c >= 'A' && c <= 'Z') || c == '_';
}

/* Words holding a digit are variable (numbers, PIDs, ids, addresses): they hash as '#'. */
static uint32_t template_hash(const unsigned char *m, size_t n, uint32_t h) {
    if (n > TEMPLATE_CAP) n = TEMPLATE_CAP;
    size_t i = 0;
    while (i < n) {
        if (!isword(m[i])) { h ^= m[i]; h *= 16777619u; i++; continue; }
        size_t j = i; int digit = 0;
        while (j < n && isword(m[j])) { if (m[j] >= '0' && m[j] <= '9') digit = 1; j++; }
        if (digit) { h ^= '#'; h *= 16777619u; }
        else h = fnv(m + i, j - i, h);
        i = j;
    }
    return h;
}

static uint16_t fold16(uint32_t h) {
    uint16_t v = (uint16_t)((h >> 16) ^ (h & 0xffff));
    return v ? v : 1;
}

/* ---------- task categories (indexes shared with journal.py CATEGORIES) ---------- */
enum { CAT_NONE = 24, CAT_KERNEL = 25, CAT_AUDIT = 26, CAT_CONSOLE = 27, CAT_JOURNAL = 28 };

/* ---------- excludes ---------- */
static char **excl; static size_t *excl_len; static int nexcl = 0;

/* ---------- block buffer ---------- */
typedef struct {
    int64_t *rt; uint32_t *src, *uid, *off; uint16_t *eid; uint8_t *prio, *cat, *flg;
    char *blob; size_t bloblen, blobcap; uint32_t n, cap;
} Block;

static void block_init(Block *b, uint32_t cap) {
    memset(b, 0, sizeof *b);
    b->cap = cap;
    b->rt = malloc(cap * 8); b->src = malloc(cap * 4); b->uid = malloc(cap * 4);
    b->off = malloc((cap + 1) * 4); b->eid = malloc(cap * 2);
    b->prio = malloc(cap); b->cat = malloc(cap); b->flg = malloc(cap);
    b->blobcap = 1 << 20; b->blob = malloc(b->blobcap);
    b->off[0] = 0;
}

static void block_flush(Block *b, char kind) {
    if (!b->n && kind == 'H') return;
    uint32_t n = b->n;
    size_t sz = (size_t)n * (8 + 4 + 4 + 2 + 1 + 1 + 1) + (n + 1) * 4 + b->bloblen;
    char *p = malloc(sz), *q = p;
    memcpy(q, b->rt, n * 8); q += n * 8;
    memcpy(q, b->src, n * 4); q += n * 4;
    memcpy(q, b->uid, n * 4); q += n * 4;
    memcpy(q, b->off, (n + 1) * 4); q += (n + 1) * 4;
    memcpy(q, b->eid, n * 2); q += n * 2;
    memcpy(q, b->prio, n); q += n;
    memcpy(q, b->cat, n); q += n;
    memcpy(q, b->flg, n); q += n;
    memcpy(q, b->blob, b->bloblen);
    out_record(kind, n, p, (uint32_t)sz);
    free(p);
    b->n = 0; b->bloblen = 0; b->off[0] = 0;
}

#define FIELD_IS(d, l, name) ((l) > sizeof(name) - 1 && !memcmp((d), name, sizeof(name) - 1))

/* Events of processes automation sessions run (tests, hidden-screen apps): the process sits in
 * an automation cgroup scope, or a core dump's environment has NFUA_AUTOMATION_PREFIXES markers
 * set.  The agent app's own executables never count.  Same rule as errorwatch.from_automation_session();
 * flag bit 4. */
typedef struct Small Small;

static char *agent_prefixes[32];
static size_t agent_prefix_lens[32];
static int n_agent_prefixes = 0;

static char *agent_scopes[32];
static size_t agent_scope_lens[32];
static int n_agent_scopes = 0;

static void init_agent_markers(void) {
    const char *p = getenv("NFUA_AUTOMATION_PREFIXES");
    if (p && *p) {
        char *copy = strdup(p);
        if (copy) {
            for (char *tok = strtok(copy, ","); tok && n_agent_prefixes < 32; tok = strtok(NULL, ",")) {
                if (*tok) {
                    agent_prefixes[n_agent_prefixes] = strdup(tok);
                    agent_prefix_lens[n_agent_prefixes] = strlen(tok);
                    n_agent_prefixes++;
                }
            }
            free(copy);
        }
    }
    if (n_agent_prefixes == 0) {
        fprintf(stderr, "evtread: NFUA_AUTOMATION_PREFIXES must be set and non-empty\n");
        exit(2);
    }
    const char *sc = getenv("NFUA_AUTOMATION_SCOPES");
    if (sc && *sc) {
        char *copy = strdup(sc);
        if (copy) {
            for (char *tok = strtok(copy, ","); tok && n_agent_scopes < 32; tok = strtok(NULL, ",")) {
                if (*tok) {
                    agent_scopes[n_agent_scopes] = strdup(tok);
                    agent_scope_lens[n_agent_scopes] = strlen(tok);
                    n_agent_scopes++;
                }
            }
            free(copy);
        }
    }
}

static int ci_contains(const char *hay, size_t hlen, const char *needle, size_t nlen) {
    if (nlen == 0) return 1;
    if (hlen < nlen) return 0;
    for (size_t i = 0; i <= hlen - nlen; i++) {
        size_t k = 0;
        while (k < nlen && tolower((unsigned char)hay[i + k]) == tolower((unsigned char)needle[k])) k++;
        if (k == nlen) return 1;
    }
    return 0;
}

static int has_agent_scope(const char *s, size_t l) {
    if (n_agent_scopes == 0) return 0;
    if (!memmem(s, l, "app-", 4) || !memmem(s, l, ".scope", 6)) return 0;
    for (int i = 0; i < n_agent_scopes; i++) {
        if (ci_contains(s, l, agent_scopes[i], agent_scope_lens[i])) return 1;
    }
    return 0;
}

static int has_agent_env(const char *e, size_t el) {
    if (n_agent_prefixes == 0) return 0;
    size_t pos = 0;
    while (pos < el) {
        const char *nl = memchr(e + pos, '\n', el - pos);
        size_t len = nl ? (size_t)(nl - (e + pos)) : (el - pos);
        const char *line = e + pos;
        const char *eq = memchr(line, '=', len);
        if (eq) {
            size_t kl = (size_t)(eq - line);
            const char *val = eq + 1;
            size_t vl = len - kl - 1;
            int marked = 0;
            for (int i = 0; i < n_agent_prefixes; i++) {
                if (kl >= agent_prefix_lens[i] && !memcmp(line, agent_prefixes[i], agent_prefix_lens[i])) {
                    marked = 1;
                    break;
                }
            }
            if (marked && vl > 0 && !(vl == 1 && val[0] == '0'))
                return 1;
        }
        pos += len + (nl ? 1 : 0);
    }
    return 0;
}

static int from_automation_session(int scope_hit, int cgroup_known, int env_hit, const Small *exe, const Small *pid);

/* Field values are only valid until the next field is read (compressed ones share one
 * buffer), so everything needed is copied as it comes by. */
struct Small { char s[512]; size_t l; int set; };

static void keep(Small *f, const char *v, size_t l) {
    if (l > sizeof f->s) l = sizeof f->s;
    memcpy(f->s, v, l); f->l = l; f->set = 1;
}

static int ci_eq(const char *a, size_t al, const char *b, size_t bl) {
    if (al != bl) return 0;
    for (size_t i = 0; i < al; i++) {
        if (tolower((unsigned char)a[i]) != tolower((unsigned char)b[i])) return 0;
    }
    return 1;
}

static int is_agent_own_exe(const char *s, size_t l) {
    const char *base = s;
    size_t bl = l;
    for (size_t i = l; i > 0; i--) {
        if (s[i - 1] == '/') { base = s + i; bl = l - i; break; }
    }
    for (int i = 0; i < n_agent_scopes; i++) {
        const char *tok = agent_scopes[i];
        size_t tl = agent_scope_lens[i];
        char pat[128];
        if (ci_eq(base, bl, tok, tl)) return 1;
        if (tl + 10 < sizeof pat) {
            snprintf(pat, sizeof pat, "%s-desktop", tok);
            if (ci_eq(base, bl, pat, tl + 8)) return 1;
            snprintf(pat, sizeof pat, "/%s-desktop/", tok);
            if (ci_contains(s, l, pat, tl + 10)) return 1;
            snprintf(pat, sizeof pat, "/%s-code/", tok);
            if (ci_contains(s, l, pat, tl + 7)) return 1;
        }
    }
    return 0;
}

static int live_phase = 0;   /* /proc fallback only for events that just happened (PIDs get reused) */

static int from_automation_session(int scope_hit, int cgroup_known, int env_hit, const Small *exe, const Small *pid) {
    if (exe->set && is_agent_own_exe(exe->s, exe->l))
        return 0;
    if (scope_hit || env_hit) return 1;
    if (live_phase && !cgroup_known && pid->set && pid->l < 12) {   /* journald missed a short-lived sender's cgroup */
        char path[64], buf[1024];
        snprintf(path, sizeof path, "/proc/%.*s/cgroup", (int)pid->l, pid->s);
        FILE *f = fopen(path, "r");
        if (f) {
            size_t n = fread(buf, 1, sizeof buf - 1, f);
            fclose(f);
            buf[n] = 0;
            if (has_agent_scope(buf, n)) return 1;
        }
    }
    return 0;
}

static void blob_reserve(Block *b, size_t more) {
    if (b->bloblen + more > b->blobcap) {
        while (b->bloblen + more > b->blobcap) b->blobcap *= 2;
        b->blob = realloc(b->blob, b->blobcap);
    }
}

/* Read the current entry into the block; 0 if excluded. */
static int add_entry(sd_journal *j, Block *b) {
    const void *d; size_t l;
    static Small ident, comm, unit, uunit, mid, trans, exe, cdexe, pid;
    ident.set = comm.set = unit.set = uunit.set = mid.set = trans.set = exe.set = cdexe.set = pid.set = 0;
    int scope_hit = 0, cgroup_known = 0, env_hit = 0;   /* automation-session evidence */
    size_t msgl = 0; int hasmsg = 0;
    int prio = 6, fac = -1; uint32_t uid = 0xffffffffu;
    sd_journal_restart_data(j);
    while (sd_journal_enumerate_available_data(j, &d, &l) > 0) {
        const char *s = d;
        for (int k = 0; k < nexcl; k++)
            if (l == excl_len[k] && !memcmp(s, excl[k], l)) return 0;
        switch (s[0]) {
        case 'M':
            if (FIELD_IS(s, l, "MESSAGE=")) {
                msgl = l - 8;
                if (msgl > MSG_CAP) msgl = MSG_CAP;
                blob_reserve(b, msgl);
                memcpy(b->blob + b->bloblen, s + 8, msgl);   /* committed below */
                hasmsg = 1;
            }
            else if (FIELD_IS(s, l, "MESSAGE_ID=")) keep(&mid, s + 11, l - 11);
            break;
        case 'P':
            if (FIELD_IS(s, l, "PRIORITY=") && l == 10 && s[9] >= '0' && s[9] <= '7') prio = s[9] - '0';
            break;
        case 'S':
            if (FIELD_IS(s, l, "SYSLOG_IDENTIFIER=")) keep(&ident, s + 18, l - 18);
            else if (FIELD_IS(s, l, "SYSLOG_FACILITY=")) {
                int v = 0, ok = l > 16 && l < 20;
                for (size_t i = 16; ok && i < l; i++) { if (s[i] < '0' || s[i] > '9') ok = 0; else v = v * 10 + s[i] - '0'; }
                if (ok && v < 24) fac = v;
            }
            break;
        case 'C':
            if (FIELD_IS(s, l, "COREDUMP_USER_UNIT=") || FIELD_IS(s, l, "COREDUMP_CGROUP=")) {
                cgroup_known = 1;
                if (has_agent_scope(s, l)) scope_hit = 1;
            }
            else if (FIELD_IS(s, l, "COREDUMP_EXE=")) keep(&cdexe, s + 13, l - 13);
            else if (FIELD_IS(s, l, "COREDUMP_ENVIRON=")) {
                if (has_agent_env(s + 17, l - 17))
                    env_hit = 1;
            }
            break;
        case '_':
            if (FIELD_IS(s, l, "_COMM=")) keep(&comm, s + 6, l - 6);
            else if (FIELD_IS(s, l, "_EXE=")) keep(&exe, s + 5, l - 5);
            else if (FIELD_IS(s, l, "_PID=")) keep(&pid, s + 5, l - 5);
            else if (FIELD_IS(s, l, "_SYSTEMD_CGROUP=")) {
                cgroup_known = 1;
                if (has_agent_scope(s, l)) scope_hit = 1;
            }
            else if (FIELD_IS(s, l, "_SYSTEMD_UNIT=")) keep(&unit, s + 14, l - 14);
            else if (FIELD_IS(s, l, "_SYSTEMD_USER_UNIT=")) {
                keep(&uunit, s + 19, l - 19);
                if (has_agent_scope(s, l)) scope_hit = 1;
            }
            else if (FIELD_IS(s, l, "_TRANSPORT=")) keep(&trans, s + 11, l - 11);
            else if (FIELD_IS(s, l, "_UID=")) {
                uint64_t v = 0; int ok = l > 5 && l < 16;
                for (size_t i = 5; ok && i < l; i++) { if (s[i] < '0' || s[i] > '9') ok = 0; else v = v * 10 + (uint64_t)(s[i] - '0'); }
                if (ok && v < 0xffffffffu) uid = (uint32_t)v;
            }
            break;
        }
    }
    const char *msg = b->blob + b->bloblen;
    if (!hasmsg) msgl = 0;
    const char *trans_s = trans.set ? trans.s : NULL; size_t transl = trans.l;
    const char *src; size_t srcl;
    if (ident.set && ident.l) { src = ident.s; srcl = ident.l; }
    else if (comm.set && comm.l) { src = comm.s; srcl = comm.l; }
    else if (uunit.set && uunit.l) { src = uunit.s; srcl = uunit.l; }
    else if (unit.set && unit.l) { src = unit.s; srcl = unit.l; }
    else if (trans_s && transl == 6 && !memcmp(trans_s, "kernel", 6)) { src = "kernel"; srcl = 6; }
    else { src = "journal"; srcl = 7; }

    uint8_t cat = CAT_NONE;
    if (fac >= 0) cat = (uint8_t)fac;
    else if (trans_s) {
        if (transl == 6 && !memcmp(trans_s, "kernel", 6)) cat = CAT_KERNEL;
        else if (transl == 5 && !memcmp(trans_s, "audit", 5)) cat = CAT_AUDIT;
        else if (transl == 6 && !memcmp(trans_s, "stdout", 6)) cat = CAT_CONSOLE;
        else if (transl == 6 && !memcmp(trans_s, "driver", 6)) cat = CAT_JOURNAL;
    }

    uint8_t flags = 0;
    if (from_automation_session(scope_hit, cgroup_known, env_hit, cdexe.set ? &cdexe : &exe, &pid)) flags |= 4;
    if (hasmsg && msgl == MSG_CAP) flags |= 2;      /* possibly cut by the data threshold */
    if (memchr(msg, '\n', msgl)) flags |= 1;

    uint16_t eid;
    if (mid.set && mid.l) eid = fold16(fnv(mid.s, mid.l, 2166136261u));
    else eid = fold16(template_hash((const unsigned char *)msg, msgl, fnv(src, srcl, 2166136261u) * 16777619u));

    uint32_t sid = intern(src, srcl);
    uint64_t rt = 0;
    sd_journal_get_realtime_usec(j, &rt);

    uint32_t i = b->n;
    b->bloblen += msgl;                 /* the message was copied there while reading */
    b->rt[i] = (int64_t)rt; b->src[i] = sid; b->uid[i] = uid; b->off[i + 1] = (uint32_t)b->bloblen;
    b->eid[i] = eid; b->prio[i] = (uint8_t)prio; b->cat[i] = cat; b->flg[i] = flags;
    b->n++;
    return 1;
}

/* ---------- opening (also re-done for the live phase, see below) ---------- */
static int o_flags = 0, o_nfiles = 0, o_nm = 0;
static const char *o_files[257];
static const char *o_boot = NULL;
static char **o_matches;

static sd_journal *open_journal_or_null(int must) {
    sd_journal *j;
    int r;
    if (o_nfiles) { o_files[o_nfiles] = NULL; r = sd_journal_open_files(&j, o_files, 0); }
    else r = sd_journal_open(&j, o_flags);
    if (r < 0) {
        if (must) fail("open journal", r);
        return NULL;
    }
    sd_journal_set_data_threshold(j, MSG_CAP);
    /* matches: a boot id applies to every OR term, so it is repeated in each */
    char bootm[64] = "";
    if (o_boot) snprintf(bootm, sizeof bootm, "_BOOT_ID=%s", o_boot);
    int term_has = 0;
    for (int i = 0; i < o_nm; i++) {
        if (!strcmp(o_matches[i], "+")) {
            if (term_has) {
                if (o_boot && (r = sd_journal_add_match(j, bootm, 0)) < 0) fail("match", r);
                if ((r = sd_journal_add_disjunction(j)) < 0) fail("match", r);
            }
            term_has = 0;
            continue;
        }
        if ((r = sd_journal_add_match(j, o_matches[i], 0)) < 0) fail(o_matches[i], r);
        term_has = 1;
    }
    if (o_boot && (term_has || o_nm == 0) && (r = sd_journal_add_match(j, bootm, 0)) < 0) fail("match", r);
    return j;
}

static sd_journal *open_journal(void) { return open_journal_or_null(1); }

int main(int argc, char **argv) {
    int follow = 0;
    uint32_t first = 300, bsize = 16384;
    uint64_t since = 0, until = 0, stop_seq = 0;
    const char *start_cursor = NULL, *plan = NULL, *unique = NULL;
    o_matches = calloc((size_t)argc, sizeof(char *));
    excl = calloc((size_t)argc, sizeof(char *)); excl_len = calloc((size_t)argc, sizeof(size_t));

    prctl(PR_SET_PDEATHSIG, SIGTERM);
    signal(SIGPIPE, SIG_DFL);
    init_agent_markers();

    for (int i = 1; i < argc; i++) {
        const char *a = argv[i];
        int more = i + 1 < argc;
        if (!strcmp(a, "--flags") && more) o_flags = atoi(argv[++i]);
        else if (!strcmp(a, "--file") && more) { if (o_nfiles < 256) o_files[o_nfiles++] = argv[++i]; else ++i; }
        else if (!strcmp(a, "--boot") && more) o_boot = argv[++i];
        else if (!strcmp(a, "--exclude") && more) { excl[nexcl] = argv[++i]; excl_len[nexcl] = strlen(excl[nexcl]); nexcl++; }
        else if (!strcmp(a, "--follow")) follow = 1;
        else if (!strcmp(a, "--first") && more) first = (uint32_t)atoi(argv[++i]);
        else if (!strcmp(a, "--block") && more) bsize = (uint32_t)atoi(argv[++i]);
        else if (!strcmp(a, "--since") && more) since = strtoull(argv[++i], NULL, 10);
        else if (!strcmp(a, "--until") && more) until = strtoull(argv[++i], NULL, 10);
        else if (!strcmp(a, "--start-cursor") && more) start_cursor = argv[++i];
        else if (!strcmp(a, "--stop-seqnum") && more) stop_seq = strtoull(argv[++i], NULL, 10);
        else if (!strcmp(a, "--plan") && more) plan = argv[++i];
        else if (!strcmp(a, "--unique") && more) unique = argv[++i];
        else o_matches[o_nm++] = argv[i];
    }
    if (first < 1) first = 1;
    if (bsize < first) bsize = first;

    sd_journal *j = open_journal();
    int r;

    /* --unique F1,F2: every value of those fields, "FIELD=value" each followed by a NUL byte */
    if (unique) {
        char *list = strdup(unique);
        for (char *tok = strtok(list, ","); tok; tok = strtok(NULL, ",")) {
            const void *d; size_t l;
            if (sd_journal_query_unique(j, tok) < 0) continue;
            while (sd_journal_enumerate_available_unique(j, &d, &l) > 0) {
                out_all(d, l);
                out_all("", 1);
            }
        }
        return 0;
    }

    /* --plan T1,T2,...: print the cursor of the first entry at or after each time (one per line) */
    if (plan) {
        char *list = strdup(plan);
        for (char *tok = strtok(list, ","); tok; tok = strtok(NULL, ",")) {
            char *c = NULL;
            if (sd_journal_seek_realtime_usec(j, strtoull(tok, NULL, 10)) >= 0 && sd_journal_next(j) > 0
                    && sd_journal_get_cursor(j, &c) >= 0) {
                printf("%s\n", c);
                free(c);
            } else printf("-\n");
        }
        return 0;
    }

    struct timespec now;
    clock_gettime(CLOCK_REALTIME, &now);
    uint64_t started = (uint64_t)now.tv_sec * 1000000u + (uint64_t)now.tv_nsec / 1000u;
    Block b;
    block_init(&b, bsize);
    uint32_t limit = first;
    uint64_t total = 0;
    char *tail_cursor = NULL;

    /* a slice: from start_cursor (inclusive) back to the entry with seqnum stop_seq (exclusive) */
    int at_entry = 0;
    if (start_cursor) {
        r = sd_journal_seek_cursor(j, start_cursor);
        if (r < 0) fail("seek cursor", r);
        at_entry = sd_journal_next(j) > 0;
        if (!at_entry) { block_flush(&b, 'H'); out_record('E', 0, NULL, 0); return 0; }
    } else if (until) r = sd_journal_seek_realtime_usec(j, until);
    else r = sd_journal_seek_tail(j);
    if (r < 0) fail("seek", r);

    while (at_entry || (r = sd_journal_previous(j)) > 0) {
        at_entry = 0;
        if (stop_seq) {
            uint64_t seq = 0;
            unsigned char sid[16];
            if (sd_journal_get_seqnum(j, &seq, sid) >= 0 && seq <= stop_seq) break;
        }
        if (!tail_cursor && follow) sd_journal_get_cursor(j, &tail_cursor);
        uint64_t rt = 0;
        sd_journal_get_realtime_usec(j, &rt);
        if (until && rt >= until) continue;
        if (since && rt < since) break;
        if (add_entry(j, &b)) total++;
        if (b.n >= limit) { block_flush(&b, 'H'); limit = limit * 4 < bsize ? limit * 4 : bsize; }
    }
    if (r < 0) fail("read", r);
    block_flush(&b, 'H');
    out_record('E', (uint32_t)total, NULL, 0);
    if (!follow) return 0;

    /* Live tail.  A fresh handle: the one that read the history keeps every old journal file
     * mapped (100+ MB of RSS); the new one only touches the active files' tails. */
    sd_journal *fresh = open_journal_or_null(0);    /* files may be gone (vacuum): then keep the old one */
    if (fresh) { sd_journal_close(j); j = fresh; }
    if (!tail_cursor || sd_journal_seek_cursor(j, tail_cursor) < 0 || sd_journal_next(j) <= 0
            || sd_journal_test_cursor(j, tail_cursor) <= 0)
        sd_journal_seek_realtime_usec(j, started);
    live_phase = 1;
    for (;;) {
        while ((r = sd_journal_next(j)) > 0) {
            add_entry(j, &b);
            if (b.n >= bsize) block_flush(&b, 'L');
        }
        if (b.n) block_flush(&b, 'L');
        r = sd_journal_wait(j, (uint64_t)-1);
        if (r < 0) fail("wait", r);
    }
}
