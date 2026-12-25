/* Live previews for Constellation: each window's own picture, caught from
 * the compositor with grim -T (the ext-image-copy-capture protocol, on
 * Sway 1.12 and Hyprland 0.54 both; it works for windows on other layers
 * and minimised ones too). Pictures stay in this process's memory only.
 *
 * One capture at a time. When the sky opens, every window is caught in
 * turn (the picked one first); while it stays open, the picked window is
 * caught again every 1.5 s and the others every 6 s, so the
 * previews are live without much work. A window that can't be caught
 * keeps its last picture, or has none (the star shows its icon).
 *
 * NEXA_GRIM=<path>: the capture program (tests); "" turns previews off. */
#ifndef NEXA_CONSTELLATION_THUMBS_H
#define NEXA_CONSTELLATION_THUMBS_H

#include <cairo.h>
#include <glib.h>

#define THUMB_SCALE 0.3   /* of the window's own size; the default of: */
extern double thumbs_scale;
#define THUMB_MAX_PX 4096 /* a picture wider or taller is refused */

/* The windows there are now (capture ids: ext-foreign-toplevel
 * identifiers, "" = can't be caught). Forgets the pictures of the others. */
void thumbs_set_windows(const unsigned long *ids, const char *const *capture, int n);
/* Start (on = 1) or stop catching; `picked`: the window to keep freshest. */
void thumbs_run(int on, unsigned long picked);
void thumbs_pick(unsigned long picked);
/* The window's last picture, or NULL. Owned by the cache. */
cairo_surface_t *thumbs_get(unsigned long id);
/* Called after every new picture of a window (to redraw it); `first`:
 * it had none before. */
void thumbs_on_change(void (*cb)(unsigned long id, int first));

/* A binary PPM (P6, maxval 255) as a cairo image, or NULL if it isn't one
 * (or is larger than THUMB_MAX_PX). */
cairo_surface_t *thumbs_from_ppm(const guint8 *b, gsize n);
#endif
