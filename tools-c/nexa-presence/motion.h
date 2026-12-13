/* nexa-presence: the pointer's movement, kept apart from GTK so it can be
 * tested without a screen (presence-test). */
#ifndef NEXA_PRESENCE_MOTION_H
#define NEXA_PRESENCE_MOTION_H

/* Slow at both ends, like a hand: 0..1 -> 0..1. */
double ease(double t);
/* How long a glide over `dist` pixels takes: short hops are quick, long
 * ones never drag (220 to 650 ms). */
int glide_ms(double dist);
/* Where the pointer is `t` (0..1) of the way from (x0, y0) to (x1, y1). */
void glide_at(double x0, double y0, double x1, double y1, double t, double *x, double *y);
/* A global rectangle in a monitor's own coordinates, clamped to it. Returns
 * 0 when nothing of it is on that monitor. */
int to_local(int ox, int oy, int ow, int oh, int x, int y, int w, int h, int *lx, int *ly, int *lw, int *lh);

#endif
