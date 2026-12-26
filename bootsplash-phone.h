/* The boot animation on a phone (bootsplash.c built with NEXA_PHONE), and
 * nothing like the PC's: a light; the Nexa Core draws itself round it; the
 * sky of the hour comes up and the honeycomb with it; the Core's ring fills
 * while the phone starts. No words. The lock screen carries on from there: the
 * comb fades and the Core goes up to its place over the date
 * (tools-c/nexa-locker/phone.h; both draw from tools-c/nexa-hive/scene.h).
 *
 * The background buffer holds the comb instead: for each pixel which tile it
 * is in, and how much of the tile's face and edge. */
#include "tools-c/nexa-hive/scene.h"

#define P_DOT 0.15f
#define P_HEX 0.75f
#define P_HEX_1 1.75f
#define P_WAIT 12.0f    /* no word about the hour by then: this clock's */
#define P_RISE 1.5f
#define T_READY 3.6f
#define AGAIN 2.6f      /* --again goes on from here: the Core drawn, the sky up */

static struct scene_tile tiles[SCENE_TILES];
static int ntiles, sky_kind = -1;
static float sky_at = -1;
static int calm;  /* the last picture (tools-c/nexa-bootframe): the comb as the lock screen has it */

/* How far a point is outside a hexagon with a point up (inside: < 0). */
static float hex_far(float x, float y, float r)
{
    float in = r * 0.8660254f - r * CORE_ROUND, px = fabsf(y), py = fabsf(x);
    float d = 2 * fminf(-0.8660254f * px + 0.5f * py, 0);
    px += d * 0.8660254f;
    py -= d * 0.5f;
    px -= clampf(px, -0.5773503f * in, 0.5773503f * in);
    py -= in;
    return (py < 0 ? -1 : 1) * hypotf(px, py) - r * CORE_ROUND;
}

static void make_background(Canvas *c)
{
    float U = scene_unit(c->w, c->h), r = SCENE_TILE_R * U;
    memset(c->bg, 0, (size_t)c->w * c->h * 3);
    ntiles = scene_comb(tiles);
    for (int i = 0; i < ntiles; i++) {
        float cx = c->w / 2.0f + tiles[i].x * U, cy = c->h * SCENE_CORE_Y + tiles[i].y * U;
        for (int y = (int)(cy - r - 2); y <= (int)(cy + r + 2); y++)
            for (int x = (int)(cx - r - 2); x <= (int)(cx + r + 2); x++) {
                if (x < 0 || y < 0 || x >= c->w || y >= c->h) continue;
                float d = hex_far(x + .5f - cx, y + .5f - cy, r);
                if (d > U) continue;
                uint8_t *p = c->bg + ((size_t)y * c->w + x) * 3;
                p[0] = (uint8_t)i;
                p[1] = (uint8_t)(255 * clampf(.5f - d, 0, 1));
                p[2] = (uint8_t)(255 * clampf(U / 2 + .5f - fabsf(d), 0, 1));
            }
    }
}

/* The sky, worked out small, made smooth on the way up; and the comb on it. */
static void draw_sky(Canvas *c, float up, const float light[SCENE_TILES])
{
    enum { S = 8 };
    int lw = c->w / S + 2, lh = c->h / S + 2;
    static uint16_t *low;
    static int had;
    if (had < lw * lh) {
        free(low);
        low = malloc((size_t)lw * lh * 3 * sizeof *low);
        had = low ? lw * lh : 0;
        if (!low) return;
    }
    float tall = (float)c->h / c->w;
    for (int y = 0; y < lh; y++)
        for (int x = 0; x < lw; x++) {
            float v[3];
            scene_sky(sky_kind < 0 ? 3 : sky_kind, up, (float)x * S / c->w, (float)y * S / c->h, tall, v);
            for (int i = 0; i < 3; i++) low[(y * lw + x) * 3 + i] = (uint16_t)(clampf(v[i], 0, 1) * 255 * 128);
        }
    /* The last bits as a pattern: dark skies would show steps otherwise. */
    static const uint8_t grain[4][4] = {{0, 8, 2, 10}, {12, 4, 14, 6}, {3, 11, 1, 9}, {15, 7, 13, 5}};
    int fill[SCENE_TILES], edge[SCENE_TILES], tint[SCENE_TILES][3], any = 0;
    for (int i = 0; i < ntiles; i++) {
        fill[i] = (int)(256 * SCENE_FILL * light[i]);
        edge[i] = (int)(256 * SCENE_EDGE * light[i]);
        any |= fill[i];
        for (int k = 0; k < 3; k++) tint[i][k] = (int)(scene_tint[sky_kind < 0 ? 3 : sky_kind][tiles[i].tint] >> (16 - 8 * k) & 255) * 128;
    }
    for (int y = 0; y < c->h; y++) {
        const uint16_t *a = low + (y / S) * lw * 3, *b = a + lw * 3;
        int fy = y % S;
        uint8_t *o = c->px + (size_t)y * c->w * 3;
        const uint8_t *m = c->bg + (size_t)y * c->w * 3;
        for (int x = 0; x < c->w; x++, o += 3, m += 3) {
            int fx = x % S, k = x / S * 3, add = grain[y & 3][x & 3] * 8;
            for (int i = 0; i < 3; i++) {
                int l = a[k + i] * (S - fy) + b[k + i] * fy, r = a[k + 3 + i] * (S - fy) + b[k + 3 + i] * fy;
                int v = (l * (S - fx) + r * fx) / (S * S);
                if (any && (m[1] | m[2])) {
                    v += (tint[m[0]][i] - v) * (fill[m[0]] * m[1] >> 8) / 256;
                    v += (255 * 128 - v) * (edge[m[0]] * m[2] >> 8) / 256;
                }
                v = (v + add) >> 7;
                o[i] = (uint8_t)(v > 255 ? 255 : v);
            }
        }
    }
}

/* The Core. hex: how much of its outline is drawn; ring: how far the ring is
 * open; full: how much of the ring is bright, the rest at `rest`. */
static void draw_core(Canvas *c, float cx, float cy, float r, float hex, float ring, float full, float rest)
{
    float hw = r * CORE_LINE / 2, rr = r * CORE_RING * ring, rw = r * CORE_RING_LINE / 2, tx = 0, ty = 0;
    if (hex > 0 && hex < 1) {  /* the round end of the line */
        int k = (int)(hex * 6);
        float f = hex * 6 - k, a = k * PI / 3, b = (k + 1) * PI / 3;
        tx = r * mixf(sinf(a), sinf(b), f);
        ty = -r * mixf(cosf(a), cosf(b), f);
    }
    int m = (int)(r + hw + 2);
    for (int y = (int)cy - m; y <= (int)cy + m; y++)
        for (int x = (int)cx - m; x <= (int)cx + m; x++) {
            float dx = x + .5f - cx, dy = y + .5f - cy, d = hypotf(dx, dy), v;
            float turn = atan2f(dx, -dy) / (2 * PI);
            if (turn < 0) turn += 1;
            v = clampf(r * CORE_DOT + .5f - d, 0, 1);
            if (ring > 0) {
                float on = clampf(rw + .5f - fabsf(d - rr), 0, 1);
                v = fmaxf(v, on * (turn <= full ? 1 : rest));
            }
            if (hex > 0) {
                /* how far round: straight sides, so not quite the angle */
                float s = turn * 6, k = floorf(s), at = (k + .5f + tanf((s - k - .5f) * PI / 3) * .8660254f) / 6;
                float on = clampf(hw + .5f - fabsf(hex_far(dx, dy, r)), 0, 1);
                if (hex < 1 && at > hex) on = 0;
                if (hex < 1) on = fmaxf(on, clampf(hw + .5f - fminf(hypotf(dx - tx, dy - ty), hypotf(dx, dy + r * .97f)), 0, 1));
                v = fmaxf(v, on);
            }
            blend(c, x, y, (RGB){255, 255, 255}, v);
        }
}

static void draw_light(Canvas *c, float cx, float cy, float r, float a)
{
    if (a <= 0) return;
    for (int y = (int)(cy - r); y <= (int)(cy + r); y++)
        for (int x = (int)(cx - r); x <= (int)(cx + r); x++) {
            float u = (sq(x + .5f - cx) + sq(y + .5f - cy)) / (r * r);
            if (u < 1) blend(c, x, y, (RGB){255, 217, 230}, a * (1 - u) * (1 - u));
        }
}

static void render(Canvas *c, float t, State *st)
{
    float U = scene_unit(c->w, c->h), cx = c->w / 2.0f, cy = c->h * SCENE_CORE_Y;
    /* The sky waits until the saved settings have told the hour. */
    if (sky_at < 0 && t >= P_HEX_1 && (sky_kind >= 0 || t > P_WAIT)) {
        time_t now = time(NULL);
        if (sky_kind < 0) sky_kind = scene_hour(localtime(&now)->tm_hour);
        sky_at = t;
    }
    float s = sky_at < 0 ? 0 : t - sky_at, light[SCENE_TILES];
    for (int i = 0; i < ntiles; i++) {
        int d = tiles[i].ring;
        /* while it waits the light goes gently out through the comb */
        float wave = calm ? 1 : 1 - .22f * scene_smooth((s - 2) / 2) * (.5f + .5f * sinf(s * 1.7f - d * 1.1f));
        light[i] = sky_at < 0 ? 0 : tiles[i].light * scene_smooth((s - .15f - .55f * (d - 1)) / .6f) * wave;
    }
    draw_sky(c, sky_at < 0 ? 0 : SCENE_RISEN * ease_in_out(s / P_RISE), light);

    float dot = ease_out(phase(t, P_DOT, P_DOT + .5f)), hex = ease_in_out(phase(t, P_HEX, P_HEX_1));
    float ring = ease_out(phase(t, P_HEX - .1f, P_HEX + .5f)), full = phase(s, 1.4f, 1.9f);
    float beat = .85f + .15f * sinf(t * 2.4f);
    draw_light(c, cx, cy, mixf(60, 130, ring) * U, mixf(.5f, .28f, ring) * dot * (1 - scene_smooth(s / 1.6f)) * beat);
    if (dot < 1 && hex <= 0) draw_disc(c, cx, cy, SCENE_CORE_R * CORE_DOT * U, (RGB){255, 255, 255}, dot);
    else draw_core(c, cx, cy, SCENE_CORE_R * U, hex, ring, full < 1 ? 1 - (1 - st->progress_shown) * full : st->progress_shown, mixf(1, .22f, full));

    if (st->quit_at >= 0) {
        int m = (int)(256 * (1 - ease_in_out(phase(t, st->quit_at, st->quit_at + T_FADE_OUT))));
        for (size_t i = 0, n = (size_t)c->w * c->h * 3; i < n; i++) c->px[i] = (uint8_t)(c->px[i] * m >> 8);
    }
}

/* Tell the running animation the sky of the system in `root`: the one chosen
 * in its Settings, or its hour in its time zone. */
static int sky_in(const char *choice, const char *zone)
{
    static const char *const name[] = {"dawn", "day", "dusk", "night"};
    char word[16] = "";
    int kind = -1;
    FILE *f = fopen(choice, "r");
    if (f) {
        if (fscanf(f, "%15s", word) == 1)
            for (int i = 0; i < 4; i++) if (!strcmp(word, name[i])) kind = i;
        fclose(f);
    }
    if (kind < 0) {
        if (access(zone, R_OK) == 0) setenv("TZ", zone, 1);
        time_t now = time(NULL);
        kind = scene_hour(localtime(&now)->tm_hour);
    }
    return kind;
}
static int sky_of(const char *root)
{
    char choice[512], zone[512], to[256];
    snprintf(choice, sizeof choice, "%s/home/user/.config/nexa/phone-sky", root);
    snprintf(zone, sizeof zone, "%s/etc/localtime", root);
    ssize_t n = readlink(zone, to, sizeof to - 1);
    if (n > 0 && to[0] == '/') {  /* a link inside that system */
        to[n] = 0;
        snprintf(zone, sizeof zone, "%s%s", root, to);
    }
    return sky_in(choice, zone);
}
/* The same, from what the start keeps of them outside the encrypted files. */
static int look_sky(const char *look)
{
    char choice[512], zone[512];
    snprintf(choice, sizeof choice, "%s/nexa/phone-sky", look);
    snprintf(zone, sizeof zone, "%s/localtime", look);
    return sky_in(choice, zone);
}
static int say_sky(const char *root)
{
    char msg[16];
    snprintf(msg, sizeof msg, "K %d", sky_of(root) & 3);
    client_send(msg, 0, 0);
    return 0;
}
