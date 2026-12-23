/* Unit tests for glass.h (springs, glass alpha) and frost.h (the frost's
 * image maths): make test. No screen needed. */
#include <stdio.h>

#include "frost.h"
#include "glass.h"

static int fails;
#define CHECK(cond, ...) do { if (cond) printf("PASS "); else { printf("FAIL "); fails++; } \
                              printf(__VA_ARGS__); printf("\n"); } while (0)

static void springs(void)
{
    const nexa_spring_preset presets[] = {NEXA_SPRING_SNAPPY, NEXA_SPRING_SMOOTH, NEXA_SPRING_GENTLE};
    const char *names[] = {"snappy", "smooth", "gentle"};
    for (int i = 0; i < 3; i++) {
        nexa_spring s;
        nexa_spring_init(&s, presets[i], 0);
        nexa_spring_set(&s, 1);
        double worst = 0, peak = 0, t = 0;
        int moving = 1;
        while (t < 2 && moving) {  /* 60 Hz frames */
            moving = nexa_spring_step(&s, 1.0 / 60);
            t += 1.0 / 60;
            double want = nexa_spring_curve(t, presets[i], 0);
            if (fabs(s.value - want) > worst) worst = fabs(s.value - want);
            if (s.value > peak) peak = s.value;
        }
        CHECK(worst < 0.01, "%s: stepping follows the exact curve (worst %.4f)", names[i], worst);
        CHECK(!moving && s.value == 1 && s.velocity == 0, "%s: comes to rest on the target (t = %.2f s)", names[i], t);
        CHECK(t < 1.0, "%s: settles within 1 s", names[i]);
        CHECK(peak <= 1.02, "%s: overshoots at most 2 %% (%.4f)", names[i], peak);
    }
    /* the same numbers as design.py: spring(0.1, 0.25, 0.86) */
    double py = 0.7812;  /* python3 -c 'from nexa_common import design; print(round(design.spring(0.1, 0.25, 0.86), 4))' */
    CHECK(fabs(nexa_spring_curve(0.1, NEXA_SPRING_SNAPPY, 0) - py) < 1e-3, "the curve matches design.spring (%.4f)",
          nexa_spring_curve(0.1, NEXA_SPRING_SNAPPY, 0));

    nexa_spring s;
    nexa_spring_init(&s, NEXA_SPRING_SMOOTH, 0);
    nexa_spring_set(&s, 300);
    for (int k = 0; k < 6; k++) nexa_spring_step(&s, 1.0 / 60);
    double v = s.velocity, x = s.value;
    nexa_spring_set(&s, 0);  /* turned around half-way */
    nexa_spring_step(&s, 1.0 / 60);
    CHECK(v > 0 && s.value > x, "a new target mid-way keeps the momentum (still moving on at first)");
    int frames = 0;
    while (nexa_spring_step(&s, 1.0 / 60) && frames < 600) frames++;
    CHECK(s.value == 0 && frames < 120, "...then comes back and rests (%d frames)", frames);

    nexa_spring_init(&s, NEXA_SPRING_SNAPPY, 0);
    nexa_spring_set(&s, 1);
    nexa_spring_step(&s, 10);  /* a stalled frame */
    CHECK(isfinite(s.value) && fabs(s.value) < 2, "a 10 s frame doesn't throw it (%.3f)", s.value);
    nexa_spring_snap(&s);
    CHECK(s.value == 1 && s.velocity == 0, "snap jumps to the target (Reduce motion)");
}

static void glass(void)
{
    nexa_glass g = {0};
    g.real_blur = 1;
    CHECK(nexa_glass_alpha(&g, 0.84, 0.72, 0.9) == 0.72, "Hyprland blurs: the material's alpha");
    CHECK(nexa_glass_alpha(&g, 0.62, 0.72, 0.9) == 0.62, "...or the theme's clear glass, if clearer");
    CHECK(nexa_glass_alpha(&g, 0.2, 0.72, 0.9) == 0.5, "...never too clear to read");
    g.real_blur = 0;
    CHECK(nexa_glass_alpha(&g, 0.84, 0.72, 0.9) == 0.9, "Sway without frost: the readable floor");
    CHECK(nexa_glass_alpha(&g, 0.95, 0.72, 0.9) == 0.95, "...or the theme's, if more solid");
    g.frost = cairo_image_surface_create(CAIRO_FORMAT_RGB24, 4, 4);
    CHECK(nexa_glass_alpha(&g, 0.94, 0.72, 0.9) == 0.72, "Sway with frost: the material's alpha");
    g.solid = 1;
    CHECK(nexa_glass_alpha(&g, 0.94, 0.72, 0.9) == 1, "Reduce transparency: solid");
    nexa_glass_free(&g);
    char p[256];
    setenv("XDG_CACHE_HOME", "/c", 1);
    nexa_frost_path(p, sizeof p, 1920, 1080);
    CHECK(!strcmp(p, "/c/nexa/frost-v1-1920x1080.png"), "frost file name (%s)", p);
    setenv("XDG_CONFIG_HOME", "/nonexistent", 1);
    int inset = nexa_glass_top_inset();
    CHECK(inset > 0 && inset < 400, "the bar's height (%d)", inset);
}

static void image(void)
{
    int fw, fh;
    frost_size(1920, 1080, &fw, &fh);
    CHECK(fw == 480 && fh == 270, "a quarter of the screen (%dx%d)", fw, fh);
    frost_size(2, 2, &fw, &fh);
    CHECK(fw == 1 && fh == 1, "never zero");
    double sc, ox, oy;
    frost_cover(1000, 1000, 400, 200, &sc, &ox, &oy);
    CHECK(fabs(sc - 0.4) < 1e-9 && fabs(ox) < 1e-9 && fabs(oy + 100) < 1e-9, "cover: square on wide crops top and bottom");
    frost_cover(2000, 500, 400, 200, &sc, &ox, &oy);
    CHECK(fabs(sc - 0.4) < 1e-9 && fabs(ox + 200) < 1e-9 && fabs(oy) < 1e-9, "cover: very wide crops the sides");

    enum { W = 64, H = 40 };
    static uint32_t px[W * H];
    for (int i = 0; i < W * H; i++) px[i] = 0xff336699u;
    frost_blur(px, W, H, W, 5, 3);
    int same = 1;
    for (int i = 0; i < W * H; i++) same &= px[i] == 0xff336699u;
    CHECK(same, "blurring one colour changes nothing");

    for (int i = 0; i < W * H; i++) px[i] = 0xff000000u;
    px[20 * W + 32] = 0xffffffffu;
    long before = 255;
    frost_blur(px, W, H, W, 3, 3);
    long sum = 0;
    int centre = px[20 * W + 32] & 0xff, near = px[20 * W + 34] & 0xff, far = px[20 * W + 50] & 0xff;
    for (int i = 0; i < W * H; i++) sum += px[i] & 0xff;
    CHECK(centre < 255 && near > 0 && far == 0, "a bright dot spreads, but only nearby (%d %d %d)", centre, near, far);
    CHECK(labs(sum - before) < 120, "blur keeps the light (sum %ld of %ld, rounding aside)", sum, before);
    CHECK((px[0] >> 24) == 0xff, "alpha stays opaque");

    uint32_t grey = 0xff808080u, red = 0xffc04040u;
    frost_saturate(&grey, 1, 1, 1, 1.5);
    frost_saturate(&red, 1, 1, 1, 1.5);
    CHECK(grey == 0xff808080u, "grey stays grey");
    CHECK(((red >> 16) & 0xff) > 0xc0 && (red & 0xff) < 0x40, "colours get stronger (%08x)", red);
    CHECK(frost_radius(480) == 14 && frost_radius(10) == 2, "blur radius follows the size");
}

int main(void)
{
    springs();
    glass();
    image();
    printf("\n%d failure(s)\n", fails);
    return fails != 0;
}
