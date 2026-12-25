#include "model.h"

#include <ctype.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

void comb_init(struct comb *c, double w, double margin, double gap)
{
    c->w = w;
    c->margin = margin;
    c->gap = gap;
    c->hex_w = (w - 2 * margin - 2 * gap) / 3;
    c->r = c->hex_w / sqrt(3);
    /* The slanted sides end up `gap` apart too. */
    c->step = (c->hex_w + gap) * sqrt(3) / 2;
}

void comb_cell(const struct comb *c, int i, double *x, double *y)
{
    int k = i % 5, row = i / 5 * 2 + (k >= 3), col = k >= 3 ? k - 3 : k;
    double pitch = c->hex_w + c->gap;
    *x = c->margin + c->hex_w / 2 + col * pitch + (k >= 3 ? pitch / 2 : 0);
    *y = c->r + row * c->step;
}

double comb_height(const struct comb *c, int n)
{
    if (n <= 0) return 0;
    double x, y;
    comb_cell(c, n - 1, &x, &y);
    return y + c->r;
}

int hex_inside(double x, double y, double r)
{
    x = fabs(x);
    y = fabs(y);
    return x <= r * sqrt(3) / 2 && y <= r - x / sqrt(3);
}

int comb_hit(const struct comb *c, int n, double x, double y)
{
    for (int i = 0; i < n; i++) {
        double cx, cy;
        comb_cell(c, i, &cx, &cy);
        if (fabs(y - cy) <= c->r && hex_inside(x - cx, y - cy, c->r + c->gap / 2)) return i;
    }
    return -1;
}

void tile_name(const char *id, const char *name, char *out, size_t cap)
{
    if (!strcmp(id, "foot") || !strcmp(id, "org.codeberg.dnkl.foot")) name = "Terminal";
    else if (!strncmp(name, "NexaOS ", 7) && name[7]) name += 7;
    else if (!strncmp(name, "Nexa ", 5) && name[5]) name += 5;
    snprintf(out, cap, "%s", name);
}

int tile_hidden(const char *id)
{
    static const char *const no[] = {
        "foot-server", "footclient", "org.codeberg.dnkl.foot-server", "org.codeberg.dnkl.footclient", "htop",
        "nexa-lock", "nexa-nexus", "nexa-power", "nexa-setup", "nexa-volume", "nexa-network", "nexa-browser-tor",
        "nexa-screenshot", "nexa-colorpicker", "nexa-start", "nexa-control"};
    for (size_t i = 0; i < sizeof no / sizeof *no; i++)
        if (!strcmp(id, no[i])) return 1;
    return 0;
}

const char *tile_icon(const char *id, const char *icon)
{
    if (!strcmp(id, "foot") || !strcmp(id, "org.codeberg.dnkl.foot")) return "nexa-terminal";
    return icon ? icon : "";
}

static int colour_after(const char **p, unsigned *out)
{
    const char *s = strstr(*p, "stop-color=\"#");
    if (!s) return -1;
    s += 13;
    char hex[7] = "";
    for (int i = 0; i < 6; i++) {
        if (!isxdigit((unsigned char)s[i])) return -1;
        hex[i] = s[i];
    }
    *out = (unsigned)strtoul(hex, NULL, 16);
    *p = s + 6;
    return 0;
}

int glyph_svg(const char *svg, char *out, size_t cap, unsigned *top, unsigned *bottom)
{
    const char *defs = strstr(svg, "</defs>"), *p = svg;
    if (!defs || colour_after(&p, top) || colour_after(&p, bottom) || p > defs) return -1;
    defs += 7;
    /* The hexagon, its rim and the glyph's shadow sit between the
     * definitions and the glyph: the last top-level group. */
    const char *glyph = NULL;
    for (const char *g = strstr(defs, "<g stroke=\"url("); g; g = strstr(g + 1, "<g stroke=\"url(")) glyph = g;
    if (!glyph) return -1;
    size_t head = (size_t)(defs - svg), tail = strlen(glyph);
    if (head + tail + 1 > cap) return -1;
    memcpy(out, svg, head);
    memcpy(out + head, glyph, tail + 1);
    return 0;
}

int free_workspace(const int *used, int n)
{
    for (int w = 1;; w++) {
        int taken = 0;
        for (int i = 0; i < n; i++) taken |= used[i] == w;
        if (!taken) return w;
    }
}

static int same_start(const char *s, const char *q)
{
    for (; *q; s++, q++)
        if (tolower((unsigned char)*s) != tolower((unsigned char)*q)) return 0;
    return 1;
}

int search_score(const char *name, const char *typed)
{
    char query[128];
    while (*typed == ' ') typed++;
    snprintf(query, sizeof query, "%s", typed);
    for (size_t n = strlen(query); n && query[n - 1] == ' ';) query[--n] = 0;
    if (!*query) return 1;
    if (same_start(name, query)) return 4;
    for (const char *s = name; *s; s++)
        if (*s == ' ' && same_start(s + 1, query)) return 3;
    for (const char *s = name; *s; s++)
        if (same_start(s, query)) return 2;
    return 0;
}

int sky_of_hour(int h)
{
    return h >= 5 && h < 9 ? 0 : h >= 9 && h < 17 ? 1 : h >= 17 && h < 21 ? 2 : 3;
}
