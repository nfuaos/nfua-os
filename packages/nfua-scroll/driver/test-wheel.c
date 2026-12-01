/* Unit test of the patched wheel function, compiled from the text of the PATCHED driver source
 * (scale_wheel_value.inc is cut out of xf86libinput.c into $OUT by build.sh).
 * Models what the X server does with the value: it adds the valuator up and sends one
 * button 4/5 click per full increment of 120 (dix/getevents.c, emulate_scroll_button_events). */
#include <math.h>
#include <stdio.h>
#include "scale_wheel_value.inc"
static int pass, fail;
#define CHECK(cond, ...) do { if (cond) { pass++; } else { fail++; printf("FAIL: " __VA_ARGS__); printf("\n"); } } while (0)

/* returns clicks emitted for `n` events of `unit` (v120 units) with `factor`; *rest = what is left */
static long run(double unit, float factor, long n, double *rest, double *sum)
{
    double acc = 0, total = 0; long clicks = 0;
    for (long i = 0; i < n; i++) {
        double v = scale_wheel_value(unit, factor);     /* driver: s->dist * v120 / 120 with dist 120 = v120 */
        total += v; acc += v;
        while (fabs(acc) >= 120.0) { clicks += acc > 0 ? 1 : -1; acc -= acc > 0 ? 120.0 : -120.0; }
    }
    *rest = acc; *sum = total;
    return clicks;
}

int main(void)
{
    const long N = 10000;
    double rest, sum;
    for (int f = 1; f <= 10; f++) {
        for (int dir = -1; dir <= 1; dir += 2) {
            long c = run(dir * 120.0, (float)f, N, &rest, &sum);
            CHECK(c == dir * f * N && rest == 0.0 && sum == dir * 120.0 * f * N, "factor %d dir %d: 10000 notches of 120 gave %ld clicks, rest %g", f, dir, c, rest);
            /* high-resolution wheels: a notch arrives in parts (15 = 1/8, 30 = 1/4, 40 = 1/3, 1 = 1/120) */
            static const double parts[] = {15, 30, 40, 60, 8, 1};
            for (unsigned k = 0; k < sizeof parts / sizeof *parts; k++) {
                long events = (long)(N * 120 / parts[k]);
                c = run(dir * parts[k], (float)f, events, &rest, &sum);
                CHECK(c == dir * f * N && rest == 0.0, "factor %d dir %d: 10000 notches in parts of %g gave %ld clicks, rest %g", f, dir, parts[k], c, rest);
            }
            /* single notch = exactly f clicks at once */
            c = run(dir * 120.0, (float)f, 1, &rest, &sum);
            CHECK(c == dir * f && rest == 0.0, "factor %d dir %d: one notch gave %ld clicks", f, dir, c);
        }
        /* up and down alternating ends where it began */
        double acc = 0;
        for (long i = 0; i < N; i++) acc += scale_wheel_value((i & 1) ? -120.0 : 120.0, (float)f);
        CHECK(acc == 0.0, "factor %d: alternating directions drift %g", f, acc);
    }
    CHECK(scale_wheel_value(120.0, 1.0f) == 120.0 && scale_wheel_value(-37.0, 1.0f) == -37.0, "factor 1 is the identity");
    CHECK(scale_wheel_value(120.0, 0.0f) == 120.0, "factor 0 leaves the value alone");
    CHECK(scale_wheel_value(120.0, -3.0f) == 120.0, "negative factor leaves the value alone");
    CHECK(scale_wheel_value(120.0, NAN) == 120.0, "NaN leaves the value alone");
    CHECK(scale_wheel_value(120.0, INFINITY) == 120.0 && scale_wheel_value(120.0, 1e9f) == 120.0, "huge factor leaves the value alone");
    CHECK(scale_wheel_value(120.0, 0.5f) == 60.0 && scale_wheel_value(120.0, 2.5f) == 300.0, "fractions that are exact stay exact");
    CHECK(scale_wheel_value(0.0, 3.0f) == 0.0, "no movement stays none");
    printf("%s: wheel function, %d checks\n", fail ? "FAIL" : "PASS", pass + fail);
    printf("%d passed, %d failed\n", pass, fail);
    return fail != 0;
}
