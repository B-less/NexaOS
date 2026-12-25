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
    static const unsigned ground[4][2] = {{0x3b2a6b, 0x7a3b62}, {0x123a5c, 0x1f6b74}, {0x3a1d5e, 0x8c3350}, {0x140f2e, 0x2b1747}};
    static const struct { double x, y, r, a; unsigned c; } light[4][4] = {
        {{0.9, 0.05, 0.75, 0.75, 0xff9a62}, {0.05, 0.45, 0.7, 0.55, 0xd0508a}, {0.95, 0.75, 0.6, 0.5, 0x5a62d8}, {0.2, 1.0, 0.6, 0.55, 0xff7f6b}},
        {{0.1, 0.0, 0.8, 0.7, 0x2f9fd0}, {1.0, 0.35, 0.7, 0.5, 0x2bb39a}, {0.0, 0.8, 0.6, 0.5, 0x3a68c8}, {0.9, 1.0, 0.6, 0.45, 0xc79a4a}},
        {{0.95, 0.1, 0.8, 0.7, 0xf0683f}, {0.0, 0.3, 0.7, 0.6, 0x8a35a8}, {0.9, 0.8, 0.65, 0.6, 0xc42f6d}, {0.1, 1.0, 0.6, 0.6, 0x3d3bb0}},
        {{0.85, 0.0, 0.75, 0.6, 0x5b2fa0}, {0.0, 0.35, 0.65, 0.5, 0x24408f}, {1.0, 0.7, 0.6, 0.5, 0x8c2c6a}, {0.15, 1.0, 0.55, 0.5, 0x1d5c78}}};
    if (kind < 0 || kind > 3) kind = 3;
    cairo_surface_t *out = cairo_image_surface_create(CAIRO_FORMAT_RGB24, w, h);
    cairo_t *c = cairo_create(out);
    double sw = w, sh = h;
    cairo_pattern_t *g = cairo_pattern_create_linear(0, 0, sw * 0.4, sh);
    unsigned a = ground[kind][0], b = ground[kind][1];
    cairo_pattern_add_color_stop_rgb(g, 0, (a >> 16) / 255.0, (a >> 8 & 255) / 255.0, (a & 255) / 255.0);
    cairo_pattern_add_color_stop_rgb(g, 1, (b >> 16) / 255.0, (b >> 8 & 255) / 255.0, (b & 255) / 255.0);
    cairo_set_source(c, g);
    cairo_paint(c);
    cairo_pattern_destroy(g);
    for (int i = 0; i < 4; i++) {
        /* Each on its own slow round, in periods that never line up. */
        static const double turn[4][2] = {{0.26, 0.18}, {0.20, 0.27}, {0.23, 0.15}, {0.17, 0.22}};
        double x = (light[kind][i].x + drift * 0.42 * sin(t * turn[i][0] + i * 1.7) * (light[kind][i].x > 0.5 ? -1 : 1)) * sw;
        double y = (light[kind][i].y + drift * 0.20 * sin(t * turn[i][1] + i * 2.3)) * sh;
        double r = light[kind][i].r * sw * (1.3 + drift * 0.16 * sin(t * 0.21 + i));
        unsigned l = light[kind][i].c;
        g = cairo_pattern_create_radial(x, y, 0, x, y, r);
        for (int k = 0; k <= 8; k++) {  /* a smooth fall-off, no visible rim */
            double u = k / 8.0, f = (1 - u * u) * (1 - u * u);
            cairo_pattern_add_color_stop_rgba(g, u, (l >> 16) / 255.0, (l >> 8 & 255) / 255.0, (l & 255) / 255.0, light[kind][i].a * 0.8 * f);
        }
        cairo_set_source(c, g);
        cairo_paint(c);
        cairo_pattern_destroy(g);
    }
    cairo_destroy(c);
    return out;
}

/* The Nexa Core, NexaOS's mark: the pointy-top hexagon with a ring and a dot
 * in it, as the boot animation draws it (bootsplash.c: the same proportions).
 * drawn: how much of it is there, 0 to 1 (the hexagon draws itself, then the
 * core appears). turn: < 0 at rest; else the ring is a third, turned so far:
 * something is being waited for. */
static inline void nexa_core_path(cairo_t *cr, double x, double y, double r)
{
    cairo_new_path(cr);
    for (int k = 0; k < 6; k++) cairo_line_to(cr, x + r * sin(k * M_PI / 3), y - r * cos(k * M_PI / 3));
    cairo_close_path(cr);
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
    cairo_set_line_width(cr, 0.13 * r);
    if (hex < 1) cairo_set_dash(cr, (double[]){len, 12 * r}, 2, 0);
    cairo_stroke(cr);
    cairo_set_dash(cr, NULL, 0, 0);
    if (core > 0) {
        double from = turn < 0 ? -M_PI / 2 : turn;
        cairo_new_path(cr);
        cairo_arc(cr, x, y, 0.5 * r * core, from, from + (turn < 0 ? 2 : 0.7) * M_PI);
        cairo_set_line_width(cr, 0.1 * r);
        cairo_stroke(cr);
        cairo_arc(cr, x, y, 0.24 * r * core, 0, 2 * M_PI);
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
