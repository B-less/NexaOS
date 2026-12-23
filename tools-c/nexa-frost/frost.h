/* The frost's image maths (nexa-frost), apart so frost-test can check it
 * without a screen or a wallpaper. Header only. */
#ifndef NEXA_FROST_H
#define NEXA_FROST_H

#include <stdint.h>
#include <stdlib.h>
#include <string.h>

/* The frost is a quarter of the screen size (at least 1 x 1). */
static inline void frost_size(int w, int h, int *fw, int *fh)
{
    *fw = w / 4 > 0 ? w / 4 : 1;
    *fh = h / 4 > 0 ? h / 4 : 1;
}

/* Blur radius at frost size: about 3 % of its width (a strong frost: the
 * panels are small, so little of the wallpaper's detail should show). */
static inline int frost_radius(int fw)
{
    int r = fw * 3 / 100;
    return r < 2 ? 2 : r;
}

/* Scale and offset (for gdk_pixbuf_scale) so an iw x ih image covers
 * fw x fh, centred, cropping what sticks out: like swaybg's "fill". */
static inline void frost_cover(int iw, int ih, int fw, int fh, double *scale, double *ox, double *oy)
{
    double sx = (double)fw / iw, sy = (double)fh / ih;
    *scale = sx > sy ? sx : sy;
    *ox = (fw - iw * *scale) / 2;
    *oy = (fh - ih * *scale) / 2;
}

/* One box blur pass along a line of n pixels (stride step), radius r, each
 * channel; edges repeat the end pixel. */
static void frost_box_line(uint32_t *px, int n, int step, int r, uint32_t *tmp)
{
    for (int i = 0; i < n; i++) tmp[i] = px[i * step];
    int win = 2 * r + 1;
    for (int ch = 0; ch < 24; ch += 8) {
        int sum = 0;
        for (int k = -r; k <= r; k++) {
            int j = k < 0 ? 0 : (k >= n ? n - 1 : k);
            sum += (tmp[j] >> ch) & 0xff;
        }
        for (int i = 0; i < n; i++) {
            uint32_t v = (uint32_t)((sum + win / 2) / win);
            px[i * step] = (px[i * step] & ~(0xffu << ch)) | v << ch;
            int out = i - r < 0 ? 0 : i - r, in = i + r + 1 >= n ? n - 1 : i + r + 1;
            sum += (int)((tmp[in] >> ch) & 0xff) - (int)((tmp[out] >> ch) & 0xff);
        }
    }
}

/* Box blur, `passes` times each way: three passes come close to a Gaussian. */
static void frost_blur(uint32_t *px, int w, int h, int stride, int r, int passes)
{
    int n = w > h ? w : h;
    uint32_t *tmp = malloc(sizeof *tmp * (size_t)n);
    if (!tmp) return;
    for (int p = 0; p < passes; p++) {
        for (int y = 0; y < h; y++) frost_box_line(px + (size_t)y * stride, w, 1, r, tmp);
        for (int x = 0; x < w; x++) frost_box_line(px + x, h, stride, r, tmp);
    }
    free(tmp);
}

/* More colourful (amount > 1) around each pixel's grey, like Hyprland's
 * vibrancy; the alpha byte is kept. */
static void frost_saturate(uint32_t *px, int w, int h, int stride, double amount)
{
    for (int y = 0; y < h; y++)
        for (int x = 0; x < w; x++) {
            uint32_t *q = px + (size_t)y * stride + x;
            double r = (*q >> 16) & 0xff, g = (*q >> 8) & 0xff, b = *q & 0xff;
            double l = 0.2126 * r + 0.7152 * g + 0.0722 * b;
            double c[3] = {l + (r - l) * amount, l + (g - l) * amount, l + (b - l) * amount};
            uint32_t v[3];
            for (int i = 0; i < 3; i++) v[i] = (uint32_t)(c[i] < 0 ? 0 : c[i] > 255 ? 255 : c[i] + 0.5);
            *q = (*q & 0xff000000u) | v[0] << 16 | v[1] << 8 | v[2];
        }
}

#endif
