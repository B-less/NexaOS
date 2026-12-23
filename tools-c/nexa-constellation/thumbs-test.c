/* Unit tests for thumbs.c: reading grim's PPM, and catching windows with a
 * stand-in grim (NEXA_GRIM) in a real main loop. */
#include "thumbs.h"

#include <gio/gio.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <unistd.h>

static int fails;
#define CHECK(c, what) do { if (c) printf("PASS %s\n", what); else { printf("FAIL %s\n", what); fails++; } } while (0)

static cairo_surface_t *ppm(const char *head, int body)
{
    GByteArray *a = g_byte_array_new();
    g_byte_array_append(a, (const guint8 *)head, (guint)strlen(head));
    for (int i = 0; i < body; i++) {
        guint8 px[3] = {(guint8)(10 + i), 20, 200};
        g_byte_array_append(a, px, 3);
    }
    cairo_surface_t *s = thumbs_from_ppm(a->data, a->len);
    g_byte_array_free(a, TRUE);
    return s;
}

static int changes;
static int firsts;
static void changed(unsigned long id, int first) { changes++, firsts += first; }

static int spin_until(int (*cond)(void), double secs)
{
    gint64 end = g_get_monotonic_time() + (gint64)(secs * 1e6);
    while (g_get_monotonic_time() < end) {
        if (cond()) return 1;
        g_main_context_iteration(NULL, FALSE);
        g_usleep(5000);
    }
    return cond();
}

static int two_caught(void) { return thumbs_get(11) && thumbs_get(12); }

int main(void)
{
    cairo_surface_t *s = ppm("P6\n3 2\n255\n", 6);
    CHECK(s && cairo_image_surface_get_width(s) == 3 && cairo_image_surface_get_height(s) == 2, "reads a PPM");
    if (s) {
        cairo_surface_flush(s);
        guint32 px = *(guint32 *)cairo_image_surface_get_data(s);
        CHECK(px == 0xff0a14c8u, "...its pixels, red green blue");
        cairo_surface_destroy(s);
    }
    s = ppm("P6 # grim\n# says\n2 1 255 ", 2);
    CHECK(s != NULL, "comments and spaces in the header");
    if (s) cairo_surface_destroy(s);
    CHECK(!ppm("P6\n3 2\n255\n", 5), "too short: refused");
    CHECK(!ppm("P5\n3 2\n255\n", 6), "not P6: refused");
    CHECK(!ppm("P6\n3 2\n65535\n", 12), "16-bit: refused");
    CHECK(!ppm("P6\n0 2\n255\n", 0), "no width: refused");
    CHECK(!ppm("P6\n99999 2\n255\n", 0), "too wide: refused");
    CHECK(!ppm("P6\n3 2\n255", 0) && !thumbs_from_ppm(NULL, 0), "nothing after the header, or nothing: refused");

    /* a stand-in grim: prints a 4x3 picture for an id, fails for "bad" */
    char dir[] = "/tmp/thumbs-test-XXXXXX";
    if (!mkdtemp(dir)) return 1;
    char *g = g_build_filename(dir, "grim", NULL), *log = g_build_filename(dir, "log", NULL);
    char *script = g_strdup_printf("#!/bin/sh\necho \"$*\" >> %s\n[ \"$2\" = bad ] && exit 1\nprintf 'P6\\n4 3\\n255\\n'\n"
                                   "head -c 36 /dev/zero\n", log);
    g_file_set_contents(g, script, -1, NULL);
    chmod(g, 0755);
    g_setenv("NEXA_GRIM", g, TRUE);
    thumbs_on_change(changed);
    unsigned long ids[] = {11, 12, 13, 14};
    const char *cap[] = {"aa11", "bb12", "bad", "x;rm"};
    thumbs_set_windows(ids, cap, 4);
    thumbs_run(1, 12);
    CHECK(spin_until(two_caught, 5), "both windows caught when the sky opens");
    CHECK(changes >= 2 && firsts == 2, "...each one redraws, saying it's its first picture");
    gchar *calls = NULL;
    g_file_get_contents(log, &calls, NULL, NULL);
    CHECK(calls && g_str_has_prefix(calls, "-T bb12 -s 0.30 -t ppm -"), "the picked window first, with grim -T ID -s 0.30 -t ppm -");
    CHECK(calls && !strstr(calls, "x;rm"), "an id that isn't letters and digits is never passed on");
    CHECK(!thumbs_get(13) && !thumbs_get(14), "a window that can't be caught: no picture");
    cairo_surface_t *pic = thumbs_get(11);
    CHECK(pic && cairo_image_surface_get_width(pic) == 4, "the picture is grim's");
    g_free(calls);
    thumbs_run(0, 0);
    unsigned long left[] = {12};
    const char *lcap[] = {"bb12"};
    thumbs_set_windows(left, lcap, 1);
    CHECK(!thumbs_get(11) && thumbs_get(12), "a closed window's picture is forgotten, the others kept");
    const char *ncap[] = {"cc12"};
    thumbs_set_windows(left, ncap, 1);
    CHECK(thumbs_get(12) != NULL, "a new capture id keeps the last picture until a new one comes");
    unlink(log);
    unlink(g);
    rmdir(dir);
    printf("\n%d failure(s)\n", fails);
    return fails != 0;
}
