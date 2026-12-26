/* Unit tests for model.c: make -C tools-c/nexa-hive test */
#include "model.h"

#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

static int bad;
#define CHECK(c, what) do { if (c) printf("PASS %s\n", what); else { printf("FAIL %s\n", what); bad++; } } while (0)

int main(int argc, char **argv)
{
    struct grid g;
    double ax, ay, bx, by, x, y;
    for (int across = 3; across <= 5; across++) {
        grid_init(&g, 720, 88, 1124, across, 2, 2);
        int first = (g.rows - 2) * across, full = g.rows * across, ok = 1;
        grid_place(&g, 0, &ax, &ay);
        grid_place(&g, across - 1, &bx, &by);
        CHECK(ay == by && fabs(ax + bx - 720) < 0.01, "a row is level, and as far from the left edge as from the right");
        grid_place(&g, across, &x, &y);
        CHECK(x == ax && y - ay > 2 * g.r + g.name_h, "the next row is straight under it, below the names");
        CHECK(fabs(ay - g.r - 88 - 2 * g.step) < 0.01, "the first page keeps two rows free");
        CHECK(grid_place(&g, first - 1, &x, &y) == 0 && y + g.r + g.name_h <= 1124, "its last row ends above the dock");
        CHECK(grid_place(&g, first, &x, &y) == 1 && x == ax && y == 88 + g.r, "the next page starts at the top");
        CHECK(grid_place(&g, first + full, &x, &y) == 2 && grid_pages(&g, first) == 1 && grid_pages(&g, first + 1) == 2 && grid_pages(&g, 0) == 1, "pages fill one after the other");
        for (int i = 0; i < 40; i++) {
            grid_place(&g, i, &x, &y);
            ok &= x - g.r > 10 && x + g.r < 710 && y + g.r + g.name_h < 1130;
        }
        CHECK(ok, "none leaves the screen");
        CHECK(grid_over(&g, 0, 0) && grid_over(&g, g.r, g.r + g.name_h * 0.6) && !grid_over(&g, g.cell_w, 0) && !grid_over(&g, 0, g.r + g.name_h + 2), "a tap on an icon or its name is on it, one beside it isn't");
    }
    grid_init(&g, 720, 88, 1124, 9, 2, 2);
    CHECK(g.across == 5, "a size that doesn't exist becomes the nearest one");
    grid_init(&g, 720, 88, 120, 4, 2, 2);
    CHECK(g.rows == 3 && grid_place(&g, 4, &x, &y) == 1, "a screen with no room still has a row");

    char n[64];
    tile_name("nexa-pulse", "Nexa Pulse", n, sizeof n);
    CHECK(!strcmp(n, "Pulse"), "\"Nexa Pulse\" is \"Pulse\" on its tile");
    tile_name("nexa-viewer", "Nexa Viewer", n, sizeof n);
    CHECK(!strcmp(n, "Photos"), "the viewer is Photos on a phone");
    tile_name("nexa-ai", "NexaOS Assistant", n, sizeof n);
    CHECK(!strcmp(n, "Assistant"), "\"NexaOS Assistant\" is \"Assistant\"");
    tile_name("foot", "Foot", n, sizeof n);
    CHECK(!strcmp(n, "Terminal") && !strcmp(tile_icon("foot", "foot"), "nexa-terminal"), "foot is the Terminal");
    tile_name("x", "Nexa ", n, sizeof n);
    CHECK(!strcmp(n, "Nexa "), "a name that is only the prefix stays");
    CHECK(tile_hidden("nexa-power") && tile_hidden("footclient") && tile_hidden("foot") && !tile_hidden("nexa-files"), "PC panels stay off the phone's home");
    CHECK(tile_original("waydroid.com.android.settings") && !tile_original("nexa-android") && !tile_original("waydroid"), "Android apps keep their own icons, NexaOS's keep the hexagon");
    CHECK(android_itself("Waydroid") && !android_itself("waydroid.com.android.settings"), "Android's own window is told from its apps'");
    CHECK(tile_hidden("Waydroid") && !tile_hidden("waydroid.com.android.settings"), "Waydroid's own entry is hidden, its apps aren't");

    int used[] = {1, 2, 4};
    CHECK(free_workspace(used, 3) == 3 && free_workspace(used, 0) == 1 && free_workspace(used, 2) == 3, "the lowest free workspace");
    CHECK(search_score("Files", "fi") > search_score("My Files", "fi") && search_score("My Files", "fi") > search_score("Profile", "fi") &&
          search_score("Notes", "fi") == 0 && search_score("Notes", " ") == 1 && search_score("Settings", " set ") == 4, "search: starts with, then a word, then anywhere");
    CHECK(sky_of_hour(6) == 0 && sky_of_hour(12) == 1 && sky_of_hour(18) == 2 && sky_of_hour(23) == 3 && sky_of_hour(2) == 3 && sky_of_hour(5) == 0, "the sky follows the hour");

    /* Every real icon named on the command line. */
    static char svg[65536], out[65536];
    int icons = 0, fine = 0;
    for (int i = 1; i < argc; i++) {
        FILE *f = fopen(argv[i], "r");
        if (!f) continue;
        svg[fread(svg, 1, sizeof svg - 1, f)] = 0;
        fclose(f);
        icons++;
        unsigned a = 0, b = 0;
        int r = glyph_svg(svg, out, sizeof out, &a, &b);
        if (r == 0 && a && strstr(out, "</svg>") && strstr(out, "-glyph\"") && !strstr(out, "-bg)\"") && !strstr(out, "opacity=\"0.2\"")) fine++;
        else printf("     %s: no glyph found\n", argv[i]);
    }
    if (argc > 1) CHECK(icons && icons == fine, "every NexaHexa icon gives its colours and its glyph alone");
    unsigned a, b;
    CHECK(glyph_svg("<svg></svg>", out, sizeof out, &a, &b) == -1 && glyph_svg("", out, sizeof out, &a, &b) == -1, "any other picture is refused");
    CHECK(glyph_svg(svg, out, 40, &a, &b) == -1, "one that doesn't fit is refused");
    printf(bad ? "%d failed\n" : "all passed\n", bad);
    return bad != 0;
}
