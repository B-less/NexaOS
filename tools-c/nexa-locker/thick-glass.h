/* The lock screen's clock sits on thick glass: the wallpaper shows through
 * it, pulled in from further inside near the edges, a little more for red
 * than blue, with a light along the rim. The same bend as the Hyprland
 * lens plugin (tools-cpp/nexa-hypr/lens.hpp), drawn once per screen size:
 * the compositor can't blur behind a lock screen, but the lock screen has
 * the wallpaper itself. */
#ifndef NEXA_LOCKER_THICK_GLASS_H
#define NEXA_LOCKER_THICK_GLASS_H

#include <cairo.h>
#include <math.h>
#include <stdint.h>

/* Distance to a pointy-top hexagon's edge (< 0 inside), and the outward
 * direction of the nearest edge. r: centre to corner. */
static inline double hex_edge(double x, double y, double r, double *nx, double *ny)
{
    double apothem = r * sqrt(3) / 2, best = -1e30;
    for (int i = 0; i < 6; i++) {
        double a = i * M_PI / 3, cx = cos(a), cy = sin(a);
        double d = x * cx + y * cy - apothem;
        if (d > best) {
            best = d;
            *nx = cx;
            *ny = cy;
        }
    }
    return best;
}

static inline uint32_t glass_sample(const uint32_t *px, int stride, int w, int h, double x, double y)
{
    int ix = (int)lround(x), iy = (int)lround(y);
    ix = ix < 0 ? 0 : ix >= w ? w - 1 : ix;
    iy = iy < 0 ? 0 : iy >= h ? h - 1 : iy;
    return px[iy * stride + ix];
}

/* src: the backdrop behind the hexagon, centred in it; returns it bent.
 * r: centre to corner; width: how far in the bend reaches; strength: how
 * far it pulls at the edge, as a share of width; rim: added brightness. */
static inline cairo_surface_t *thick_glass(cairo_surface_t *src, double r, double width, double strength, int rim)
{
    cairo_surface_flush(src);
    int w = cairo_image_surface_get_width(src), h = cairo_image_surface_get_height(src);
    cairo_surface_t *out = cairo_image_surface_create(CAIRO_FORMAT_ARGB32, w, h);
    if (cairo_surface_status(out) != CAIRO_STATUS_SUCCESS) return out;
    const uint32_t *in = (const uint32_t *)cairo_image_surface_get_data(src);
    uint32_t *to = (uint32_t *)cairo_image_surface_get_data(out);
    int is = cairo_image_surface_get_stride(src) / 4, os = cairo_image_surface_get_stride(out) / 4;
    static const double share[3] = {1.0, 0.93, 0.86};  /* red, green, blue */
    for (int y = 0; y < h; y++) {
        for (int x = 0; x < w; x++) {
            double nx = 0, ny = 0;
            double d = hex_edge(x + 0.5 - w / 2.0, y + 0.5 - h / 2.0, r, &nx, &ny);
            double t = 1 + d / width;
            t = t < 0 ? 0 : t > 1 ? 1 : t;
            double pull = strength * width * t * t;
            uint32_t v = 0xff000000u;
            for (int c = 0; c < 3; c++) {
                int shift = 16 - 8 * c;
                uint32_t s = glass_sample(in, is, w, h, x - nx * pull * share[c], y - ny * pull * share[c]);
                int val = (int)((s >> shift) & 0xff);
                if (d < 0 && d > -2.5) val += (int)(rim * (1 + d / 2.5));
                v |= (uint32_t)(val > 255 ? 255 : val) << shift;
            }
            to[y * os + x] = v;
        }
    }
    cairo_surface_mark_dirty(out);
    return out;
}

#endif
