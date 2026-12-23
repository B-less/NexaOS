/* Hexa 2 glass and motion for NexaOS's C tools (docs/HEXA_POLISH_PLAN.md,
 * phase 2). Header only: include it, nothing to link but cairo and libm.
 *
 * Springs: the same presets and maths as common/nexa_common/design.py
 * (SPRINGS, spring()), so drawn motion matches Hyprland's curves and the
 * Python side. A spring keeps its velocity, so a flick or a change of
 * target mid-way carries on smoothly instead of restarting.
 *
 * Glass: a surface fills its shape with
 *   1. the frost: on Sway (no compositor blur) a pre-blurred copy of the
 *      wallpaper that nexa-frost writes, drawn where the surface sits on
 *      the screen, so it looks like frosted glass at almost no cost;
 *      Hyprland blurs for real, so nothing is drawn there;
 *   2. the tint: the theme colour at the material's alpha;
 *   3. the edge light: a thin bright line along the top edge.
 * Reduce transparency (lock.conf's opacity is 1.00 then) makes it solid.
 */
#ifndef NEXA_GLASS_H
#define NEXA_GLASS_H

#include <cairo.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <time.h>

/* ------------------------------------------------------------ springs */

typedef struct { double response, damping; } nexa_spring_preset;

static const nexa_spring_preset NEXA_SPRING_SNAPPY = {0.25, 0.86};  /* state changes, toggles */
static const nexa_spring_preset NEXA_SPRING_SMOOTH = {0.38, 0.92};  /* panels sliding out */
static const nexa_spring_preset NEXA_SPRING_GENTLE = {0.50, 1.00};  /* pages, large moves */

typedef struct {
    double value, velocity, target;
    nexa_spring_preset p;
} nexa_spring;

/* Position (0 -> 1) of a spring released at t = 0 from 0 towards 1 with a
 * starting velocity (units per second): design.spring() in Python. */
static inline double nexa_spring_curve(double t, nexa_spring_preset p, double v0)
{
    if (t <= 0) return 0;
    double w = 2 * M_PI / p.response;
    if (p.damping < 1) {
        double wd = w * sqrt(1 - p.damping * p.damping), a = p.damping * w;
        double b = (a - v0) / wd;
        return 1 - exp(-a * t) * (cos(wd * t) + b * sin(wd * t));
    }
    return 1 - exp(-w * t) * (1 + (w - v0) * t);
}

static inline void nexa_spring_init(nexa_spring *s, nexa_spring_preset p, double value)
{
    s->p = p;
    s->value = s->target = value;
    s->velocity = 0;
}

/* Move the target; the spring keeps its current position and speed. */
static inline void nexa_spring_set(nexa_spring *s, double target) { s->target = target; }

/* Jump straight to the target (Reduce motion). */
static inline void nexa_spring_snap(nexa_spring *s)
{
    s->value = s->target;
    s->velocity = 0;
}

/* Advance by dt seconds, exactly (the closed-form solution from the
 * current position and speed, so any frame time gives the same path).
 * Returns 1 while still moving, 0 once at rest on the target. */
static inline int nexa_spring_step(nexa_spring *s, double dt)
{
    if (dt > 0.25) dt = 0.25;  /* a stalled frame must not throw it */
    if (dt <= 0) return s->value != s->target || s->velocity != 0;
    double w = 2 * M_PI / s->p.response, z = s->p.damping;
    double d0 = s->value - s->target, v0 = s->velocity, d, v;
    if (z < 1) {
        double a = z * w, wd = w * sqrt(1 - z * z);
        double B = (v0 + a * d0) / wd, e = exp(-a * dt), co = cos(wd * dt), si = sin(wd * dt);
        d = e * (d0 * co + B * si);
        v = e * ((B * wd - a * d0) * co - (d0 * wd + a * B) * si);
    } else if (z == 1) {
        double B = v0 + w * d0, e = exp(-w * dt);
        d = (d0 + B * dt) * e;
        v = (B - w * (d0 + B * dt)) * e;
    } else {
        double q = w * sqrt(z * z - 1), r1 = -z * w + q, r2 = -z * w - q;
        double C1 = (v0 - r2 * d0) / (r1 - r2), C2 = d0 - C1;
        d = C1 * exp(r1 * dt) + C2 * exp(r2 * dt);
        v = C1 * r1 * exp(r1 * dt) + C2 * r2 * exp(r2 * dt);
    }
    s->value = s->target + d;
    s->velocity = v;
    double span = fabs(s->target) > 1 ? fabs(s->target) : 1;
    if (fabs(d) < 0.001 * span && fabs(v) < 0.01 * span) {
        nexa_spring_snap(s);
        return 0;
    }
    return 1;
}

/* -------------------------------------------------------------- glass */

typedef struct {
    cairo_surface_t *frost;   /* quarter-size blurred wallpaper, or NULL */
    int screen_w, screen_h;   /* the screen (logical px) the frost covers */
    int real_blur;            /* the compositor blurs (Hyprland) */
    int solid;                /* Reduce transparency */
    time_t frost_mtime;
    double checked_at;        /* when the frost file was last looked at */
} nexa_glass;

static inline double nexa_glass_now(void)
{
    struct timespec ts;
    clock_gettime(CLOCK_MONOTONIC, &ts);
    return ts.tv_sec + ts.tv_nsec / 1e9;
}

/* ~/.cache/nexa/frost-v1-WxH.png, as nexa-frost writes it. */
static inline void nexa_frost_path(char *buf, size_t n, int w, int h)
{
    const char *cache = getenv("XDG_CACHE_HOME"), *home = getenv("HOME");
    if (cache && *cache) snprintf(buf, n, "%s/nexa/frost-v1-%dx%d.png", cache, w, h);
    else snprintf(buf, n, "%s/.cache/nexa/frost-v1-%dx%d.png", home ? home : "/tmp", w, h);
}

/* Call when the theme (lock.conf) or the screen size changes, and before
 * drawing (cheap: it looks at the frost file at most every 5 s, and loads
 * it again only when nexa-frost has written a new one). */
static inline void nexa_glass_update(nexa_glass *g, int screen_w, int screen_h, double opacity)
{
    g->real_blur = getenv("HYPRLAND_INSTANCE_SIGNATURE") != NULL;
    g->solid = opacity >= 0.995;
    int resized = screen_w != g->screen_w || screen_h != g->screen_h;
    double now = nexa_glass_now();
    if (!resized && g->checked_at > 0 && now - g->checked_at < 5) return;
    g->checked_at = now;
    g->screen_w = screen_w;
    g->screen_h = screen_h;
    char path[1024];
    nexa_frost_path(path, sizeof path, screen_w, screen_h);
    struct stat st;
    if (g->real_blur || g->solid || screen_w <= 0 || stat(path, &st) != 0) {
        if (g->frost) cairo_surface_destroy(g->frost);
        g->frost = NULL;
        g->frost_mtime = 0;
        return;
    }
    if (g->frost && !resized && st.st_mtime == g->frost_mtime) return;
    cairo_surface_t *s = cairo_image_surface_create_from_png(path);
    if (cairo_surface_status(s) != CAIRO_STATUS_SUCCESS) {
        cairo_surface_destroy(s);
        return;
    }
    if (g->frost) cairo_surface_destroy(g->frost);
    g->frost = s;
    g->frost_mtime = st.st_mtime;
}

/* How solid the tint is. opacity: the theme's (lock.conf); material: the
 * material's alpha over blur (design.MATERIALS: thin 0.58, regular 0.72);
 * floor: how solid it must be with nothing blurred behind it (Sway before
 * nexa-frost has run), to stay readable. Over blur it is the material, or
 * the theme's own glass if that is clearer (the "clear" glass), never so
 * clear that text gets hard to read (0.5). */
static inline double nexa_glass_alpha(const nexa_glass *g, double opacity, double material, double floor)
{
    if (g->solid) return 1;
    if (g->real_blur || g->frost) {
        double a = opacity < material ? opacity : material;
        return a > 0.5 ? a : 0.5;
    }
    double a = opacity > floor ? opacity : floor;
    return a < 1 ? a : 1;
}

/* How far down the bar pushes surfaces anchored to the top: Waybar's
 * height, or 0 when it hides itself (Settings > Desktop > top bar). */
static inline int nexa_glass_top_inset(void)
{
    const char *cfg = getenv("XDG_CONFIG_HOME"), *home = getenv("HOME");
    char path[1024], buf[4096];
    if (cfg && *cfg) snprintf(path, sizeof path, "%s/nexa/topbar", cfg);
    else snprintf(path, sizeof path, "%s/.config/nexa/topbar", home ? home : "/tmp");
    FILE *f = fopen(path, "r");
    if (f) {
        size_t n = fread(buf, 1, sizeof buf - 1, f);
        buf[n] = 0;
        fclose(f);
        if (!strncmp(buf, "autohide", 8)) return 0;
    }
    int h = 38;
    f = fopen("/etc/xdg/waybar/config", "r");
    if (f) {
        size_t n = fread(buf, 1, sizeof buf - 1, f);
        buf[n] = 0;
        fclose(f);
        const char *p = strstr(buf, "\"height\"");
        if (p && (p = strchr(p, ':'))) h = atoi(p + 1);
    }
    return h > 0 && h < 400 ? h : 38;
}

/* Fill the current path with glass. (sx, sy): where the path's (0, 0) is on
 * the screen. The path stays, for a stroke after. */
static inline void nexa_glass_fill(const nexa_glass *g, cairo_t *cr, double sx, double sy,
                                   double alpha, double r, double gr, double b)
{
    if (g->frost && !g->solid && !g->real_blur) {
        cairo_save(cr);
        cairo_clip_preserve(cr);
        cairo_translate(cr, -sx, -sy);
        cairo_scale(cr, (double)g->screen_w / cairo_image_surface_get_width(g->frost),
                    (double)g->screen_h / cairo_image_surface_get_height(g->frost));
        cairo_set_source_surface(cr, g->frost, 0, 0);
        cairo_pattern_set_filter(cairo_get_source(cr), CAIRO_FILTER_GOOD);
        cairo_pattern_set_extend(cairo_get_source(cr), CAIRO_EXTEND_PAD);
        cairo_paint(cr);
        cairo_restore(cr);
    }
    cairo_set_source_rgba(cr, r, gr, b, alpha);
    cairo_fill_preserve(cr);
}

/* The edge light: a 1 px line from (x0, y) to (x1, y), inside the shape.
 * Brighter on dark themes' glass; nothing on solid surfaces. */
static inline void nexa_glass_edge(const nexa_glass *g, cairo_t *cr, double x0, double x1, double y, int dark)
{
    if (g->solid) return;
    cairo_save(cr);
    cairo_set_source_rgba(cr, 1, 1, 1, dark ? 0.13 : 0.45);
    cairo_set_line_width(cr, 1);
    cairo_move_to(cr, x0, y + 0.5);
    cairo_line_to(cr, x1, y + 0.5);
    cairo_stroke(cr);
    cairo_restore(cr);
}

static inline void nexa_glass_free(nexa_glass *g)
{
    if (g->frost) cairo_surface_destroy(g->frost);
    g->frost = NULL;
}

#endif
