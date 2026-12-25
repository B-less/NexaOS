/* nexa-hive: the parts with no screen in them (the comb's geometry, app
 * names, icon files, workspaces, search), unit-tested by hive-test.c. */
#ifndef NEXA_HIVE_MODEL_H
#define NEXA_HIVE_MODEL_H
#include <stddef.h>

/* The comb: rows of 3 and 2 pointy-top hexagons in turn, nested. */
struct comb {
    double w;       /* the screen's width */
    double margin, gap;
    double hex_w;   /* a hexagon's width; its radius is hex_w / sqrt(3) */
    double r, step; /* radius; distance between rows */
};
void comb_init(struct comb *c, double w, double margin, double gap);
/* Centre of cell i, from the top left of the comb (row 0's centres are at y = r). */
void comb_cell(const struct comb *c, int i, double *x, double *y);
/* Height of a comb with n cells. */
double comb_height(const struct comb *c, int n);
/* The cell at (x, y), or -1. */
int comb_hit(const struct comb *c, int n, double x, double y);
/* Inside a pointy-top hexagon of radius r around (0, 0)? */
int hex_inside(double x, double y, double r);

/* An app's name on a tile: "Nexa Pulse" -> "Pulse", foot -> "Terminal". */
void tile_name(const char *id, const char *name, char *out, size_t cap);
/* Apps that make no sense on a phone's home (PC panels, helpers). */
int tile_hidden(const char *id);
/* Which icon file has this app's glyph, if it isn't its own icon's name. */
const char *tile_icon(const char *id, const char *icon);

/* A NexaHexa app icon (SVG): its two colours (0xRRGGBB), and the same file
 * with only the glyph left. 0, or -1 if it isn't one. */
int glyph_svg(const char *svg, char *out, size_t cap, unsigned *top, unsigned *bottom);

/* The lowest workspace number (1..) not in used[]. */
int free_workspace(const int *used, int n);

/* 0 = no match, else better matches are higher: starts with the query,
 * a word starts with it, contains it. Case doesn't matter (ASCII). */
int search_score(const char *name, const char *query);

/* Which of the day's four skies: 0 dawn (5-9), 1 day (9-17), 2 dusk
 * (17-21), 3 night. */
int sky_of_hour(int hour);
#endif
