/* nexa-hive: the parts with no screen in them (the grid's geometry, app
 * names, icon files, workspaces, search), unit-tested by hive-test.c. */
#ifndef NEXA_HIVE_MODEL_H
#define NEXA_HIVE_MODEL_H
#include <stddef.h>

/* The home's grid: straight rows and columns of icons (pointy-top hexagons),
 * each with its name under it. */
struct grid {
    int across;     /* icons in a row: 3 (large), 4, 5 (small) */
    double margin;  /* beside the outer columns */
    double cell_w, step;  /* from one column, and one row, to the next */
    double r;       /* an icon's radius */
    double name_h;  /* the name's room under it */
};
/* unit: a 360th of the screen's width. */
void grid_init(struct grid *g, double w, int across, double unit);
/* Centre of icon i, from the grid's top left (row 0's are at y = r). */
void grid_cell(const struct grid *g, int i, double *x, double *y);
/* Height of a grid of n icons. */
double grid_height(const struct grid *g, int n);
/* The app at (x, y): its icon, its name or just beside them; or -1. */
int grid_hit(const struct grid *g, int n, double x, double y);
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
