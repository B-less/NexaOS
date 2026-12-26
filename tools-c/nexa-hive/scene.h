/* What a phone shows from the first light to the lock screen, in numbers that
 * bootsplash (plain C on the framebuffer) and nexa-locker (cairo) both draw
 * from: the sky of the hour, the honeycomb, and the Nexa Core's shape. The
 * boot animation ends inside the lock screen, so they have to agree.
 * Lengths are in U, a 360th of the screen's width. */
#ifndef NEXA_SCENE_H
#define NEXA_SCENE_H
#include <math.h>
#include <stdlib.h>

/* The skies: dawn, day, dusk, night. A ground from the top to the bottom, and
 * four soft lights (place and size in screens, strength, colour). */
static const unsigned scene_ground[4][2] = {{0x3b2a6b, 0x7a3b62}, {0x123a5c, 0x1f6b74}, {0x3a1d5e, 0x8c3350}, {0x140f2e, 0x2b1747}};
static const struct { double x, y, r, a; unsigned c; } scene_light[4][4] = {
    {{0.9, 0.05, 0.75, 0.75, 0xff9a62}, {0.05, 0.45, 0.7, 0.55, 0xd0508a}, {0.95, 0.75, 0.6, 0.5, 0x5a62d8}, {0.2, 1.0, 0.6, 0.55, 0xff7f6b}},
    {{0.1, 0.0, 0.8, 0.7, 0x2f9fd0}, {1.0, 0.35, 0.7, 0.5, 0x2bb39a}, {0.0, 0.8, 0.6, 0.5, 0x3a68c8}, {0.9, 1.0, 0.6, 0.45, 0xc79a4a}},
    {{0.95, 0.1, 0.8, 0.7, 0xf0683f}, {0.0, 0.3, 0.7, 0.6, 0x8a35a8}, {0.9, 0.8, 0.65, 0.6, 0xc42f6d}, {0.1, 1.0, 0.6, 0.6, 0x3d3bb0}},
    {{0.85, 0.0, 0.75, 0.6, 0x5b2fa0}, {0.0, 0.35, 0.65, 0.5, 0x24408f}, {1.0, 0.7, 0.6, 0.5, 0x8c2c6a}, {0.15, 1.0, 0.55, 0.5, 0x1d5c78}}};
/* The colours of the honeycomb in each. */
static const unsigned scene_tint[4][7] = {
    {0xff9a62, 0xee7a9a, 0x8a6cf0, 0x5a62d8, 0xd0508a, 0xffb27a, 0xa24bd6},
    {0x4fc3e8, 0x2bb39a, 0x5a8cf0, 0x3a68c8, 0x3fa7a0, 0xd8b060, 0x4a90d9},
    {0xff9a62, 0xee4579, 0x8a5cf0, 0x5a62d8, 0xd0508a, 0xff7f6b, 0xa24bd6},
    {0x7a4fd0, 0xa0408a, 0x4a5cc8, 0x2f6a90, 0x8c2c6a, 0x5b6ae0, 0x9a4bc0}};

#define SCENE_CORE_Y 0.46f     /* the Core while starting, in screens */
#define SCENE_CORE_R 56.0f
#define SCENE_LOCK_Y 44.0f     /* and on the lock screen, over the date */
#define SCENE_LOCK_R 16.0f
#define SCENE_RISEN 0.75f      /* how far the sky is up while starting */
#define SCENE_TILE_R 52.6f     /* a hexagon of the comb, and from one to the next */
#define SCENE_PITCH 118.0f
#define SCENE_RINGS 3
#define SCENE_TILES 36
#define SCENE_FILL 0.42f       /* a tile: its colour's strength, its edge's */
#define SCENE_EDGE 0.35f
/* The Core, in parts of its radius: corners, line, ring, ring's line, dot. */
#define CORE_ROUND 0.2f
#define CORE_LINE 0.105f
#define CORE_RING 0.42f
#define CORE_RING_LINE 0.1f
#define CORE_DOT 0.13f

static inline float scene_unit(float w, float h) { return fminf(w, h / 2) / 360; }
static inline float scene_clamp(float v) { return v < 0 ? 0 : v > 1 ? 1 : v; }
static inline float scene_smooth(float v) { v = scene_clamp(v); return v * v * (3 - 2 * v); }

/* Which sky an hour has. */
static inline int scene_hour(int h) { return h >= 5 && h < 9 ? 0 : h >= 9 && h < 17 ? 1 : h >= 17 && h < 21 ? 2 : 3; }

struct scene_tile { float x, y, light; int ring, tint; };
/* The comb round the Core (its middle is 0, 0). */
static inline int scene_comb(struct scene_tile out[SCENE_TILES])
{
    int n = 0;
    for (int q = -SCENE_RINGS; q <= SCENE_RINGS; q++)
        for (int s = -SCENE_RINGS; s <= SCENE_RINGS; s++) {
            int d = abs(q) > abs(s) ? abs(q) : abs(s);
            if (abs(q + s) > d) d = abs(q + s);
            if (d == 0 || d > SCENE_RINGS) continue;
            out[n++] = (struct scene_tile){SCENE_PITCH * (q + s * 0.5f), SCENE_PITCH * 0.866f * s,
                                           (1 - (d - 1) / (SCENE_RINGS + 0.6f)) * (0.75f + 0.25f * sinf(q * 7 + s * 3)),
                                           d, ((q * 3 + s * 5) % 7 + 7) % 7};
        }
    return n;
}

/* The sky at x, y (0..1 of the screen, which is `tall` times as high as
 * wide): 0..1 for red, green, blue. up: 0 it is dark, 1 it is all there. */
static inline void scene_sky(int kind, float up, float x, float y, float tall, float out[3])
{
    unsigned a = scene_ground[kind][0], b = scene_ground[kind][1];
    float t = scene_clamp((x * 0.4f + y * tall * tall) / (0.16f + tall * tall));
    static const float dark[3] = {0.031f, 0.024f, 0.07f};
    for (int i = 0; i < 3; i++) {
        float p = (a >> (16 - 8 * i) & 255) / 255.0f, q = (b >> (16 - 8 * i) & 255) / 255.0f;
        out[i] = p + (q - p) * t;
    }
    for (int k = 0; k < 4; k++) {
        float r = (float)scene_light[kind][k].r * 1.3f, dx = x - (float)scene_light[kind][k].x;
        float dy = (y - (float)scene_light[kind][k].y - (1 - up) * 0.9f) * tall, u = (dx * dx + dy * dy) / (r * r);
        if (u >= 1) continue;
        float s = (float)scene_light[kind][k].a * 0.8f * (1 - u) * (1 - u);
        for (int i = 0; i < 3; i++) out[i] += ((scene_light[kind][k].c >> (16 - 8 * i) & 255) / 255.0f - out[i]) * s;
    }
    if (up >= 1) return;
    float dim = fminf(1, 0.6f + 0.54f * up), p = up > 0 ? (1 - y) / (2.2f * up) : 2, m;
    float m0 = fminf(1, 1.6f * up) * dim, m1 = fminf(1, 1.2f * up) * dim, m2 = dim * scene_smooth((up - 0.75f) / 0.25f);
    if (p < 0.45f) m = m0 + (m1 - m0) * p / 0.45f;
    else m = m1 + (m2 - m1) * fminf(1, (p - 0.45f) / 0.55f);
    for (int i = 0; i < 3; i++) out[i] = dark[i] + (out[i] - dark[i]) * m;
}
#endif
