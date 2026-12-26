/* What the phone's home (nexa-hive) and its lock screen (nexa-locker) share:
 * the sky behind them (dawn, day, dusk, night: soft lights on a deep ground,
 * dark enough everywhere for white text), the clock, and panes of glass. */
#ifndef NEXA_SKY_H
#define NEXA_SKY_H
#include <cairo.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <time.h>

#include "model.h"
#include "scene.h"

/* A choice made in Settings: the first word of ~/.config/nexa/NAME. */
static inline const char *nexa_pref(const char *name, char *buf, size_t n)
{
    char p[600];
    const char *c = getenv("XDG_CONFIG_HOME"), *h = getenv("HOME");
    if (c && *c) snprintf(p, sizeof p, "%s/nexa/%s", c, name);
    else snprintf(p, sizeof p, "%s/.config/nexa/%s", h ? h : "", name);
    FILE *f = fopen(p, "r");
    if (!f || !fgets(buf, (int)n, f)) buf[0] = 0;
    if (f) fclose(f);
    buf[strcspn(buf, " \t\r\n")] = 0;
    return buf;
}

/* The time as Settings > Date & time wants it (~/.config/nexa/clock: "12h",
 * else 24 hours): the hour and the minutes. */
static inline void nexa_clock(const struct tm *tm, char hour[4], char min[4])
{
    char v[16];
    int h = tm->tm_hour, twelve = !strcmp(nexa_pref("clock", v, sizeof v), "12h");
    snprintf(hour, 4, twelve ? "%d" : "%02d", (unsigned char)(twelve ? (h + 11) % 12 + 1 : h));
    snprintf(min, 4, "%02d", (unsigned char)tm->tm_min);
}

/* The sky of this hour, or the one chosen in Settings > Home screen
 * (~/.config/nexa/phone-sky). NEXA_HIVE_HOUR=<0-23>: of that hour. */
static inline int nexa_sky_now(void)
{
    static const char *const name[] = {"dawn", "day", "dusk", "night"};
    char v[16];
    nexa_pref("phone-sky", v, sizeof v);
    for (int i = 0; i < 4; i++) if (!strcmp(v, name[i])) return i;
    const char *h = getenv("NEXA_HIVE_HOUR");
    time_t t = time(NULL);
    struct tm tm;
    localtime_r(&t, &tm);
    return sky_of_hour(h && *h ? atoi(h) : tm.tm_hour);
}

/* t: seconds the lights have drifted; drift: how far from their places they
 * may go, 0 (the home: they rest) to 1 (the lock screen). */
static inline cairo_surface_t *nexa_sky(int kind, int w, int h, double t, double drift)
{
    if (kind < 0 || kind > 3) kind = 3;
    cairo_surface_t *out = cairo_image_surface_create(CAIRO_FORMAT_RGB24, w, h);
    cairo_t *c = cairo_create(out);
    double sw = w, sh = h;
    cairo_pattern_t *g = cairo_pattern_create_linear(0, 0, sw * 0.4, sh);
    unsigned a = scene_ground[kind][0], b = scene_ground[kind][1];
    cairo_pattern_add_color_stop_rgb(g, 0, (a >> 16) / 255.0, (a >> 8 & 255) / 255.0, (a & 255) / 255.0);
    cairo_pattern_add_color_stop_rgb(g, 1, (b >> 16) / 255.0, (b >> 8 & 255) / 255.0, (b & 255) / 255.0);
    cairo_set_source(c, g);
    cairo_paint(c);
    cairo_pattern_destroy(g);
    for (int i = 0; i < 4; i++) {
        /* Each on its own slow round, in periods that never line up. */
        static const double turn[4][2] = {{0.26, 0.18}, {0.20, 0.27}, {0.23, 0.15}, {0.17, 0.22}};
        double x = (scene_light[kind][i].x + drift * 0.42 * sin(t * turn[i][0] + i * 1.7) * (scene_light[kind][i].x > 0.5 ? -1 : 1)) * sw;
        double y = (scene_light[kind][i].y + drift * 0.20 * sin(t * turn[i][1] + i * 2.3)) * sh;
        double r = scene_light[kind][i].r * sw * (1.3 + drift * 0.16 * sin(t * 0.21 + i));
        unsigned l = scene_light[kind][i].c;
        g = cairo_pattern_create_radial(x, y, 0, x, y, r);
        for (int k = 0; k <= 8; k++) {  /* a smooth fall-off, no visible rim */
            double u = k / 8.0, f = (1 - u * u) * (1 - u * u);
            cairo_pattern_add_color_stop_rgba(g, u, (l >> 16) / 255.0, (l >> 8 & 255) / 255.0, (l & 255) / 255.0, scene_light[kind][i].a * 0.8 * f);
        }
        cairo_set_source(c, g);
        cairo_paint(c);
        cairo_pattern_destroy(g);
    }
    cairo_destroy(c);
    return out;
}

/* The Nexa Core, NexaOS's mark: the pointy-top hexagon with a ring and a dot
 * in it, as the phone's boot animation draws it (scene.h).
 * drawn: how much of it is there, 0 to 1 (the hexagon draws itself, then the
 * core appears). turn: < 0 at rest; else the ring is a third, turned so far:
 * something is being waited for. */
static inline void nexa_core_path(cairo_t *cr, double x, double y, double r)
{
    double round = CORE_ROUND * r, d = r - round / cos(M_PI / 6), up = -M_PI / 2;
    cairo_new_path(cr);
    cairo_arc(cr, x, y - d, round, up, up + M_PI / 6);  /* from the middle of the top */
    for (int k = 1; k < 6; k++) {
        double a = up + k * M_PI / 3;
        cairo_arc(cr, x + d * cos(a), y + d * sin(a), round, a - M_PI / 6, a + M_PI / 6);
    }
    cairo_arc(cr, x, y - d, round, up - M_PI / 6, up);
    cairo_close_path(cr);
}
/* full: how much of the ring is bright; the rest is faint. */
static inline void nexa_core_ring(cairo_t *cr, double x, double y, double r, double from, double full, double alpha)
{
    cairo_set_line_width(cr, CORE_RING_LINE * r);
    if (full < 1) {
        cairo_new_path(cr);
        cairo_arc(cr, x, y, CORE_RING * r, 0, 2 * M_PI);
        cairo_set_source_rgba(cr, 1, 1, 1, 0.22 * alpha);
        cairo_stroke(cr);
        cairo_set_source_rgba(cr, 1, 1, 1, alpha);
    }
    cairo_new_path(cr);
    cairo_arc(cr, x, y, CORE_RING * r, from, from + full * 2 * M_PI);
    cairo_stroke(cr);
}
static inline void nexa_core(cairo_t *cr, double x, double y, double r, double drawn, double turn, double alpha)
{
    double hex = fmin(1, drawn / 0.65), core = fmax(0, fmin(1, (drawn - 0.6) / 0.4)), len = 6 * r * hex;
    core = 1 - (1 - core) * (1 - core);
    if (len <= 0) return;
    cairo_save(cr);
    cairo_set_line_cap(cr, CAIRO_LINE_CAP_ROUND);
    cairo_set_line_join(cr, CAIRO_LINE_JOIN_ROUND);
    cairo_set_source_rgba(cr, 1, 1, 1, alpha);
    nexa_core_path(cr, x, y, r);
    cairo_set_line_width(cr, CORE_LINE * r);
    if (hex < 1) cairo_set_dash(cr, (double[]){len, 12 * r}, 2, 0);
    cairo_stroke(cr);
    cairo_set_dash(cr, NULL, 0, 0);
    if (core > 0) {
        if (turn < 0) nexa_core_ring(cr, x, y, r * core, 0, 1, alpha);
        else nexa_core_ring(cr, x, y, r * core, turn, 0.35, alpha);
        cairo_new_path(cr);
        cairo_arc(cr, x, y, CORE_DOT * r * core, 0, 2 * M_PI);
        cairo_fill(cr);
    }
    cairo_restore(cr);
}

/* The shape of icons, keys and round buttons: NexaOS's hexagon, a point up,
 * its corners rounded. About as wide as a circle of radius r, a little taller. */
static inline void nexa_hexagon(cairo_t *cr, double cx, double cy, double r)
{
    double round = 0.32 * r, d = 1.13 * r - round / cos(M_PI / 6);
    cairo_new_path(cr);
    for (int i = 0; i < 6; i++) {
        double a = (i * 2 - 3) * M_PI / 6;
        cairo_arc(cr, cx + d * cos(a), cy + d * sin(a), round, a - M_PI / 6, a + M_PI / 6);
    }
    cairo_close_path(cr);
}

/* Fill the current path as a pane of glass, from y down to y + h: light in
 * it, and along its edges. The sky is soft already, so it needs no blur. */
static inline void nexa_pane(cairo_t *cr, double y, double h, double unit, double light, double alpha)
{
    cairo_set_source_rgba(cr, 1, 1, 1, light * alpha);
    cairo_fill_preserve(cr);
    cairo_pattern_t *g = cairo_pattern_create_linear(0, y, 0, y + h);
    cairo_pattern_add_color_stop_rgba(g, 0, 1, 1, 1, 0.42 * alpha);
    cairo_pattern_add_color_stop_rgba(g, 0.5, 1, 1, 1, 0.08 * alpha);
    cairo_pattern_add_color_stop_rgba(g, 1, 1, 1, 1, 0.2 * alpha);
    cairo_set_source(cr, g);
    cairo_set_line_width(cr, 0.8 * unit);
    cairo_stroke(cr);
    cairo_pattern_destroy(g);
}
#endif
