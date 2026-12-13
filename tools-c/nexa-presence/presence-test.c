/* Unit tests for the pointer's movement (no screen): make test */
#include "motion.h"
#include <math.h>
#include <stdio.h>

static int fails;
#define CHECK(c, what) do { if (c) printf("PASS %s\n", what); else { printf("FAIL %s\n", what); fails++; } } while (0)

int main(void)
{
    CHECK(ease(0) == 0 && ease(1) == 1 && fabs(ease(0.5) - 0.5) < 1e-9, "the glide starts and ends exactly");
    CHECK(ease(0.1) < 0.1 && ease(0.9) > 0.9, "slow at both ends");
    double prev = 0;
    int up = 1;
    for (int i = 1; i <= 100; i++) {
        double e = ease(i / 100.0);
        if (e < prev) up = 0;
        prev = e;
    }
    CHECK(up, "never moves backwards");
    CHECK(glide_ms(0) == 220 && glide_ms(400) == 360 && glide_ms(5000) == 650, "short hops quick, long ones capped");
    double x, y;
    glide_at(10, 20, 110, 220, 1, &x, &y);
    CHECK(x == 110 && y == 220, "lands on the target");
    glide_at(10, 20, 110, 220, 0.5, &x, &y);
    CHECK(fabs(x - 60) < 1e-9 && fabs(y - 120) < 1e-9, "halfway is halfway");
    int lx, ly, lw, lh;
    CHECK(to_local(1920, 0, 1280, 800, 2000, 100, 50, 30, &lx, &ly, &lw, &lh) && lx == 80 && ly == 100 && lw == 50 && lh == 30,
          "a rectangle on the second monitor, in its own coordinates");
    CHECK(!to_local(1920, 0, 1280, 800, 100, 100, 50, 30, &lx, &ly, &lw, &lh), "one on another monitor isn't drawn");
    CHECK(to_local(0, 0, 1280, 800, 1250, 790, 100, 100, &lx, &ly, &lw, &lh) && lw == 30 && lh == 10, "clamped at the edge");
    printf("\n%d failure(s)\n", fails);
    return fails != 0;
}
