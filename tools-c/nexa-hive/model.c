#include "model.h"
#include "scene.h"

#include <ctype.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <strings.h>

void grid_init(struct grid *g, double w, double top, double bottom, int across, int kept, double unit)
{
    static const double part[] = {0.62, 0.68, 0.72};  /* of its column an icon takes */
    g->across = across = across < 3 ? 3 : across > 5 ? 5 : across;
    g->margin = 12 * unit;
    g->cell_w = (w - 2 * g->margin) / across;
    g->r = g->cell_w * part[across - 3] / 2;
    g->name_h = 20 * unit;
    g->top = top;
    double least = 2 * g->r + g->name_h + 7 * unit;
    g->rows = (int)((bottom - top) / least);
    if (g->rows < kept + 1) g->rows = kept + 1;
    g->step = (bottom - top) / g->rows;
    g->kept = kept;
}

int grid_place(const struct grid *g, int i, double *x, double *y)
{
    int page = 0, first = (g->rows - g->kept) * g->across, row = g->kept;
    if (i >= first) {
        int full = g->rows * g->across;
        page = 1 + (i - first) / full;
        i = (i - first) % full;
        row = 0;
    }
    row += i / g->across;
    *x = g->margin + (i % g->across + 0.5) * g->cell_w;
    *y = g->top + g->r + row * g->step;
    return page;
}

int grid_pages(const struct grid *g, int n)
{
    double x, y;
    return n <= 0 ? 1 : 1 + grid_place(g, n - 1, &x, &y);
}

int grid_over(const struct grid *g, double dx, double dy)
{
    return fabs(dx) <= g->cell_w / 2 && dy >= -g->r && dy < g->r + g->name_h;
}

void tile_name(const char *id, const char *name, char *out, size_t cap)
{
    if (!strcmp(id, "foot") || !strcmp(id, "org.codeberg.dnkl.foot")) name = "Terminal";
    else if (!strcmp(id, "nexa-viewer")) name = "Photos";
    else if (!strncmp(name, "NexaOS ", 7) && name[7]) name += 7;
    else if (!strncmp(name, "Nexa ", 5) && name[5]) name += 5;
    snprintf(out, cap, "%s", name);
}

int tile_hidden(const char *id)
{
    static const char *const no[] = {
        "foot", "org.codeberg.dnkl.foot", "foot-server", "footclient", "org.codeberg.dnkl.foot-server", "org.codeberg.dnkl.footclient", "htop",
        "nexa-lock", "nexa-nexus", "nexa-power", "nexa-setup", "nexa-volume", "nexa-network", "nexa-browser-tor",
        "nexa-screenshot", "nexa-colorpicker", "nexa-start", "nexa-control",
        "Waydroid"  /* "Android Apps" opens it */};
    for (size_t i = 0; i < sizeof no / sizeof *no; i++)
        if (!strcmp(id, no[i])) return 1;
    return 0;
}

int tile_original(const char *id)
{
    return !strncmp(id, "waydroid.", 9);
}

int android_itself(const char *id)
{
    return !strcasecmp(id, "waydroid");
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
    return scene_hour(h);
}
