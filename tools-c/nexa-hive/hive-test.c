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
    struct comb c;
    comb_init(&c, 720, 28, 12);
    double ax, ay, bx, by, x, y;
    comb_cell(&c, 0, &ax, &ay);
    comb_cell(&c, 2, &bx, &by);
    CHECK(fabs(ax - c.hex_w / 2 - 28) < 0.01 && fabs(bx + c.hex_w / 2 - 692) < 0.01 && ay == by, "three tiles fill the width between the margins");
    comb_cell(&c, 3, &x, &y);
    comb_cell(&c, 1, &bx, &by);
    CHECK(fabs(x - (ax + bx) / 2) < 0.01 && y > ay, "the next row nests between them");
    CHECK(fabs(hypot(x - ax, y - ay) - (c.hex_w + 12)) < 0.01, "every neighbour is the same distance away");
    int ok = 1;
    for (int i = 0; i < 23; i++) {
        comb_cell(&c, i, &x, &y);
        ok &= comb_hit(&c, 23, x, y) == i && comb_hit(&c, 23, x + c.hex_w * 0.45, y) == i && comb_hit(&c, 23, x, y - c.r * 0.9) == i;
        ok &= x - c.hex_w / 2 > 27.9 && x + c.hex_w / 2 < 692.1;
    }
    CHECK(ok, "a tap on a tile finds that tile, and none leaves the screen");
    CHECK(comb_hit(&c, 23, 2, 2) == -1 && comb_hit(&c, 1, 360, c.r) == -1, "a tap beside the comb finds none");
    CHECK(comb_height(&c, 0) == 0 && comb_height(&c, 5) > comb_height(&c, 3) && comb_height(&c, 5) == comb_height(&c, 4), "height grows by rows");

    char n[64];
    tile_name("nexa-pulse", "Nexa Pulse", n, sizeof n);
    CHECK(!strcmp(n, "Pulse"), "\"Nexa Pulse\" is \"Pulse\" on its tile");
    tile_name("nexa-ai", "NexaOS Assistant", n, sizeof n);
    CHECK(!strcmp(n, "Assistant"), "\"NexaOS Assistant\" is \"Assistant\"");
    tile_name("foot", "Foot", n, sizeof n);
    CHECK(!strcmp(n, "Terminal") && !strcmp(tile_icon("foot", "foot"), "nexa-terminal"), "foot is the Terminal");
    tile_name("x", "Nexa ", n, sizeof n);
    CHECK(!strcmp(n, "Nexa "), "a name that is only the prefix stays");
    CHECK(tile_hidden("nexa-power") && tile_hidden("footclient") && !tile_hidden("nexa-files"), "PC panels stay off the phone's home");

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
