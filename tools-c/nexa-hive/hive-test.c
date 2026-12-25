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
    int ok = 1;
    for (int across = 3; across <= 5; across++) {
        grid_init(&g, 720, across, 2);
        grid_cell(&g, 0, &ax, &ay);
        grid_cell(&g, across - 1, &bx, &by);
        grid_cell(&g, across, &x, &y);
        ok = ay == by && fabs(ax + bx - 720) < 0.01;
        CHECK(ok, "a row is level, and as far from the left edge as from the right");
        CHECK(x == ax && y - ay > 2 * g.r + g.name_h, "the next row is straight under it, below the names");
        ok = 1;
        for (int i = 0; i < 23; i++) {
            grid_cell(&g, i, &x, &y);
            ok &= grid_hit(&g, 23, x, y) == i && grid_hit(&g, 23, x + g.r * 0.8, y) == i && grid_hit(&g, 23, x, y + g.r + g.name_h * 0.6) == i;
            ok &= x - g.r > 10 && x + g.r < 710;
        }
        CHECK(ok, "a tap on an icon or its name finds that app, and none leaves the screen");
    }
    grid_init(&g, 720, 9, 2);
    CHECK(g.across == 5, "a size that doesn't exist becomes the nearest one");
    CHECK(grid_hit(&g, 23, 2, 2) == -1 && grid_hit(&g, 1, 360, g.r) == -1, "a tap beside the icons finds none");
    CHECK(grid_height(&g, 0) == 0 && grid_height(&g, 6) > grid_height(&g, 5) && grid_height(&g, 5) == grid_height(&g, 1), "height grows by rows");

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
