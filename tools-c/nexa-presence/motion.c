#include "motion.h"
#include <math.h>

double ease(double t)
{
    if (t <= 0) return 0;
    if (t >= 1) return 1;
    return t < 0.5 ? 4 * t * t * t : 1 - pow(-2 * t + 2, 3) / 2;
}

int glide_ms(double dist)
{
    double ms = 220 + fabs(dist) * 0.35;
    return (int)(ms > 650 ? 650 : ms);
}

void glide_at(double x0, double y0, double x1, double y1, double t, double *x, double *y)
{
    double e = ease(t);
    *x = x0 + (x1 - x0) * e;
    *y = y0 + (y1 - y0) * e;
}

int to_local(int ox, int oy, int ow, int oh, int x, int y, int w, int h, int *lx, int *ly, int *lw, int *lh)
{
    int x0 = x - ox, y0 = y - oy, x1 = x0 + (w > 0 ? w : 0), y1 = y0 + (h > 0 ? h : 0);
    if (x1 < 0 || y1 < 0 || x0 > ow || y0 > oh) return 0;
    x0 = x0 < 0 ? 0 : x0;
    y0 = y0 < 0 ? 0 : y0;
    x1 = x1 > ow ? ow : x1;
    y1 = y1 > oh ? oh : y1;
    *lx = x0;
    *ly = y0;
    *lw = x1 - x0;
    *lh = y1 - y0;
    return 1;
}
