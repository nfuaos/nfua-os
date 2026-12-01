/* Pixel helpers for nfua-paint (loaded with ctypes; Python fallbacks live in fastops.py).

   All functions work on 32-bit QImage rows (Format_RGB32 / ARGB32 / ARGB32_Premultiplied):
   little-endian bytes B, G, R, A per pixel.  `use_alpha` = 0 ignores the 4th byte (RGB32).

   Build: gcc -O2 -shared -fPIC -o _fastops.so fastops.c  (fastops.py does this by itself) */
#include <stdint.h>
#include <stdlib.h>
#include <string.h>

static inline int pdiff(const uint8_t *a, const uint8_t *b, int use_alpha)
{
    int d = abs(a[0] - b[0]), t;
    t = abs(a[1] - b[1]); if (t > d) d = t;
    t = abs(a[2] - b[2]); if (t > d) d = t;
    if (use_alpha) { t = abs(a[3] - b[3]); if (t > d) d = t; }
    return d;
}

/* Scanline flood fill from (sx, sy): every 4-connected pixel within `tol` (max channel
   difference) of the seed colour gets mask = 255.  bbox = x0, y0, x1, y1 (exclusive).
   Returns the number of filled pixels, -1 on allocation failure. */
long flood_mask(const uint8_t *px, int w, int h, int stride, int sx, int sy, int tol,
                int use_alpha, uint8_t *mask, int *bbox)
{
    if (sx < 0 || sy < 0 || sx >= w || sy >= h) return 0;
    uint8_t seed[4];
    memcpy(seed, px + (size_t)sy * stride + (size_t)sx * 4, 4);
    size_t cap = 4096, n = 0;
    int *stack = malloc(cap * 2 * sizeof(int));
    if (!stack) return -1;
    long count = 0;
    int bx0 = sx, by0 = sy, bx1 = sx, by1 = sy;
    stack[0] = sx; stack[1] = sy; n = 1;
#define INSIDE(x, y) (!mask[(size_t)(y) * w + (x)] && \
        pdiff(px + (size_t)(y) * stride + (size_t)(x) * 4, seed, use_alpha) <= tol)
    while (n) {
        n--;
        int x = stack[2 * n], y = stack[2 * n + 1];
        if (!INSIDE(x, y)) continue;
        int l = x, r = x;
        while (l > 0 && INSIDE(l - 1, y)) l--;
        while (r < w - 1 && INSIDE(r + 1, y)) r++;
        memset(mask + (size_t)y * w + l, 255, (size_t)(r - l + 1));
        count += r - l + 1;
        if (l < bx0) bx0 = l;
        if (r > bx1) bx1 = r;
        if (y < by0) by0 = y;
        if (y > by1) by1 = y;
        for (int dy = -1; dy <= 1; dy += 2) {
            int ny = y + dy;
            if (ny < 0 || ny >= h) continue;
            int in_run = 0;
            for (int i = l; i <= r; i++) {
                int ok = INSIDE(i, ny);
                if (ok && !in_run) {
                    if (n == cap) {
                        cap *= 2;
                        int *ns = realloc(stack, cap * 2 * sizeof(int));
                        if (!ns) { free(stack); return -1; }
                        stack = ns;
                    }
                    stack[2 * n] = i; stack[2 * n + 1] = ny; n++;
                }
                in_run = ok;
            }
        }
    }
#undef INSIDE
    free(stack);
    bbox[0] = bx0; bbox[1] = by0; bbox[2] = bx1 + 1; bbox[3] = by1 + 1;
    return count;
}

/* Count of pixels in a line (start p, `len` pixels, `step` bytes apart) further than tol
   from ref. */
static long line_outliers(const uint8_t *p, int len, long step, const uint8_t *ref, int tol, int use_alpha)
{
    long bad = 0;
    for (int i = 0; i < len; i++, p += step)
        if (pdiff(p, ref, use_alpha) > tol) bad++;
    return bad;
}

/* The most common of three samples (first, middle, last) of a line: the border colour. */
static void line_ref(const uint8_t *p, int len, long step, uint8_t *ref)
{
    const uint8_t *a = p, *b = p + (long)(len / 2) * step, *c = p + (long)(len - 1) * step;
    if (!memcmp(b, c, 4)) a = b;
    memcpy(ref, a, 4);
}

/* Bounds after trimming near-uniform borders.  Each side has its own border colour,
   taken from that side's full outer line before anything is trimmed (the most common of
   its first, middle and last pixel), so a uniform panel next to a black bar is not eaten.
   A line belongs to the border while at most `noise_permille` per mille of its pixels
   differ from that colour by more than tol.  Top/bottom first (full width), then
   left/right inside the remaining rows.  out = x0, y0, x1, y1 (exclusive); returns 0
   when nothing but border is left (out = full picture). */
int trim_bounds(const uint8_t *px, int w, int h, int stride, int tol, int use_alpha,
                int noise_permille, int *out)
{
    uint8_t rt[4], rb[4], rl[4], rr[4];
    int y0 = 0, y1 = h, x0 = 0, x1 = w;
    long allow;
    line_ref(px, w, 4, rt);
    line_ref(px + (size_t)(h - 1) * stride, w, 4, rb);
    line_ref(px, h, stride, rl);
    line_ref(px + (size_t)(w - 1) * 4, h, stride, rr);
    allow = (long)w * noise_permille / 1000;
    while (y0 < y1 && line_outliers(px + (size_t)y0 * stride, w, 4, rt, tol, use_alpha) <= allow) y0++;
    if (y0 == y1) { out[0] = 0; out[1] = 0; out[2] = w; out[3] = h; return 0; }
    while (y1 > y0 && line_outliers(px + (size_t)(y1 - 1) * stride, w, 4, rb, tol, use_alpha) <= allow) y1--;
    int rows = y1 - y0;
    allow = (long)rows * noise_permille / 1000;
    const uint8_t *top = px + (size_t)y0 * stride;
    while (x0 < x1 && line_outliers(top + (size_t)x0 * 4, rows, stride, rl, tol, use_alpha) <= allow) x0++;
    while (x1 > x0 && line_outliers(top + (size_t)(x1 - 1) * 4, rows, stride, rr, tol, use_alpha) <= allow) x1--;
    if (x0 == x1) { out[0] = 0; out[1] = 0; out[2] = w; out[3] = h; return 0; }
    out[0] = x0; out[1] = y0; out[2] = x1; out[3] = y1;
    return 1;
}

/* Straight content edges.  hrun[y] (1 <= y < h) = longest horizontal run of pixels that
   differ by more than thr from the pixel above (an edge between rows y-1 and y);
   vrun[x] (1 <= x < w) = longest vertical run differing from the pixel on the left. */
void edge_runs(const uint8_t *px, int w, int h, int stride, int thr, int use_alpha,
               int *hrun, int *vrun)
{
    int *cur = calloc((size_t)w, sizeof(int));
    if (!cur) return;
    memset(hrun, 0, sizeof(int) * (size_t)h);
    memset(vrun, 0, sizeof(int) * (size_t)w);
    for (int y = 0; y < h; y++) {
        const uint8_t *row = px + (size_t)y * stride;
        const uint8_t *up = y ? row - stride : NULL;
        int run = 0, best = 0;
        for (int x = 0; x < w; x++) {
            const uint8_t *p = row + (size_t)x * 4;
            if (up) {
                if (pdiff(p, up + (size_t)x * 4, use_alpha) > thr) { if (++run > best) best = run; }
                else run = 0;
            }
            if (x) {
                if (pdiff(p, p - 4, use_alpha) > thr) { if (++cur[x] > vrun[x]) vrun[x] = cur[x]; }
                else cur[x] = 0;
            }
        }
        if (y) hrun[y] = best;
    }
    free(cur);
}

/* Pixels where two equally sized pictures differ (tests). */
long count_diff(const uint8_t *a, int sa, const uint8_t *b, int sb, int w, int h)
{
    long n = 0;
    for (int y = 0; y < h; y++) {
        const uint32_t *ra = (const uint32_t *)(a + (size_t)y * sa), *rb = (const uint32_t *)(b + (size_t)y * sb);
        for (int x = 0; x < w; x++) n += ra[x] != rb[x];
    }
    return n;
}
