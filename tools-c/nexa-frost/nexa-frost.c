/* nexa-frost: the frosted wallpaper for glass on Sway (Hexa 2, phase 2).
 *
 * Sway can't blur what is behind a surface, so the panels (Orbit, Deck,
 * Signals, the bar) paint a blurred copy of the wallpaper under their tint
 * instead: this program makes it. For each screen size it writes
 * ~/.cache/nexa/frost-v1-WxH.png, the wallpaper scaled to cover the screen
 * (as swaybg/nexa-living's "fill"), blurred and a little more colourful,
 * at a quarter of the size (it is blurred: cairo scales it up smoothly when
 * drawing, and it stays small on disk and in memory). frost-current.png is
 * the first screen's, for the bar: waybar-frost.css next to it is the
 * bar's style with the frost under its tint (nexa-bar uses it on Sway).
 *
 * Nothing is redone while the frost is newer than the wallpaper, so it can
 * run at every session start; Settings runs it after a wallpaper change.
 * The panels notice the new file by themselves (glass.h); the bar is told
 * to reload its style (SIGUSR2).
 *
 *   nexa-frost [--wallpaper PATH] [--size WxH ...] [--force] [--quiet]
 *
 * Without --size it asks the display for its screens. The wallpaper is
 * the Living backgrounds' one (~/.config/nexa/magic.json "living"
 * "wallpaper") or /usr/share/backgrounds/nexaos/wallpaper.png.
 */
#define _GNU_SOURCE
#include <errno.h>
#include <gdk-pixbuf/gdk-pixbuf.h>
#include <gdk/gdk.h>
#include <math.h>
#include <signal.h>
#include <spawn.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/stat.h>
#include <sys/wait.h>
#include <unistd.h>

#include "frost.h"
#include "glass.h"
#include "json.h"

extern char **environ;

#define DEFAULT_WALLPAPER "/usr/share/backgrounds/nexaos/wallpaper.png"

static char *read_file(const char *path, size_t max)
{
    FILE *f = fopen(path, "rb");
    if (!f) return NULL;
    char *buf = malloc(max + 1);
    size_t n = buf ? fread(buf, 1, max, f) : 0;
    fclose(f);
    if (!buf) return NULL;
    buf[n] = 0;
    return buf;
}

static void wallpaper_path(char *out, size_t n)
{
    snprintf(out, n, "%s", DEFAULT_WALLPAPER);
    const char *cfg = getenv("XDG_CONFIG_HOME"), *home = getenv("HOME");
    char path[1024];
    if (cfg && *cfg) snprintf(path, sizeof path, "%s/nexa/magic.json", cfg);
    else snprintf(path, sizeof path, "%s/.config/nexa/magic.json", home ? home : "/tmp");
    char *t = read_file(path, 1 << 16);
    struct jdoc d = {0};
    if (t && json_parse(&d, t) == 0) {
        int lv = json_get(&d, 0, "living");
        const char *wp = lv >= 0 ? json_str(&d, lv, "wallpaper", NULL) : NULL;
        if (wp && *wp) snprintf(out, n, "%s", wp);
        json_free(&d);
    }
    free(t);
}

static int mkdirs(const char *dir)
{
    char tmp[1024];
    snprintf(tmp, sizeof tmp, "%s", dir);
    for (char *p = tmp + 1; *p; p++) {
        if (*p != '/') continue;
        *p = 0;
        mkdir(tmp, 0755);
        *p = '/';
    }
    return mkdir(tmp, 0755) == 0 || errno == EEXIST ? 0 : -1;
}

/* Write the frost for a w x h screen; 1 written, 0 already fresh, -1 error. */
static int make_frost(GdkPixbuf *wall, time_t wall_mtime, int w, int h, int force, const char *current)
{
    char path[1024];
    nexa_frost_path(path, sizeof path, w, h);
    struct stat st;
    if (!force && stat(path, &st) == 0 && st.st_mtime >= wall_mtime) {
        if (current) {  /* keep frost-current.png the first screen's */
            struct stat cs;
            if (stat(current, &cs) != 0 || cs.st_mtime < st.st_mtime) {
                cairo_surface_t *s = cairo_image_surface_create_from_png(path);
                if (cairo_surface_status(s) == CAIRO_STATUS_SUCCESS) cairo_surface_write_to_png(s, current);
                cairo_surface_destroy(s);
                return 1;
            }
        }
        return 0;
    }
    int fw, fh;
    frost_size(w, h, &fw, &fh);
    /* cover: scale the wallpaper so it fills fw x fh, centred, cropped */
    int iw = gdk_pixbuf_get_width(wall), ih = gdk_pixbuf_get_height(wall);
    double sc, ox, oy;
    frost_cover(iw, ih, fw, fh, &sc, &ox, &oy);
    GdkPixbuf *small = gdk_pixbuf_new(GDK_COLORSPACE_RGB, FALSE, 8, fw, fh);
    if (!small) return -1;
    gdk_pixbuf_scale(wall, small, 0, 0, fw, fh, ox, oy, sc, sc, GDK_INTERP_BILINEAR);
    cairo_surface_t *s = cairo_image_surface_create(CAIRO_FORMAT_RGB24, fw, fh);
    unsigned char *dst = cairo_image_surface_get_data(s);
    int dstride = cairo_image_surface_get_stride(s);
    const unsigned char *src = gdk_pixbuf_read_pixels(small);
    int sstride = gdk_pixbuf_get_rowstride(small);
    for (int y = 0; y < fh; y++)
        for (int x = 0; x < fw; x++) {
            const unsigned char *p = src + y * sstride + x * 3;
            uint32_t *q = (uint32_t *)(dst + y * dstride) + x;
            *q = 0xff000000u | (uint32_t)p[0] << 16 | (uint32_t)p[1] << 8 | p[2];
        }
    g_object_unref(small);
    cairo_surface_flush(s);
    frost_blur((uint32_t *)dst, fw, fh, dstride / 4, frost_radius(fw), 3);
    frost_saturate((uint32_t *)dst, fw, fh, dstride / 4, 1.18);
    cairo_surface_mark_dirty(s);
    char dir[1024];
    snprintf(dir, sizeof dir, "%s", path);
    *strrchr(dir, '/') = 0;
    mkdirs(dir);
    char tmp[1100];
    snprintf(tmp, sizeof tmp, "%s.tmp", path);
    int ok = cairo_surface_write_to_png(s, tmp) == CAIRO_STATUS_SUCCESS && rename(tmp, path) == 0;
    if (ok && current) {
        snprintf(tmp, sizeof tmp, "%s.tmp", current);
        ok = cairo_surface_write_to_png(s, tmp) == CAIRO_STATUS_SUCCESS && rename(tmp, current) == 0;
    }
    cairo_surface_destroy(s);
    return ok ? 1 : -1;
}

/* The bar's style on Sway (nexa-bar uses it): the theme's own, with the
 * frost under the tint. The tint colour comes from the theme's style
 * (@nexa_bar_glass, themes.waybar_css), so a theme change needs nothing
 * from here. Written next to the frost; 0 on success. */
static int write_bar_css(const char *frost_png)
{
    const char *cfg = getenv("XDG_CONFIG_HOME"), *home = getenv("HOME");
    char style[1024], css[1024], tmp[1100];
    if (cfg && *cfg) snprintf(style, sizeof style, "%s/waybar/style.css", cfg);
    else snprintf(style, sizeof style, "%s/.config/waybar/style.css", home ? home : "/tmp");
    snprintf(css, sizeof css, "%s", frost_png);
    char *slash = strrchr(css, '/');
    snprintf(slash + 1, sizeof css - (slash + 1 - css), "waybar-frost.css");
    snprintf(tmp, sizeof tmp, "%s.tmp", css);
    /* paths go into CSS strings: refuse anything that could end one */
    if (strpbrk(style, "\"\\\n") || strpbrk(frost_png, "\"\\\n")) return -1;
    FILE *f = fopen(tmp, "w");
    if (!f) return -1;
    fprintf(f, "/* Written by nexa-frost: the bar's glass on Sway, a blurred copy of the\n"
               " * wallpaper under the theme's tint. Remade with the frost. */\n"
               "@import url(\"file://%s\");\n"
               "window#waybar {\n"
               "    background-color: transparent;\n"
               "    background-image: linear-gradient(@nexa_bar_glass, @nexa_bar_glass), url(\"file://%s\");\n"
               "    background-size: auto, 100%% auto;\n"
               "    background-position: 0 0, 0 0;\n"
               "    background-repeat: no-repeat;\n"
               "}\n", style, frost_png);
    int ok = fclose(f) == 0 && rename(tmp, css) == 0;
    return ok ? 0 : -1;
}

static void reload_bar(void)
{
    char uid[32];
    snprintf(uid, sizeof uid, "%u", (unsigned)getuid());
    char *argv[] = {"pkill", "-USR2", "-u", uid, "-x", "waybar", NULL};
    pid_t pid;
    if (posix_spawnp(&pid, "pkill", NULL, NULL, argv, environ) == 0) waitpid(pid, NULL, 0);
}

int main(int argc, char **argv)
{
    char wallpaper[1024] = "";
    int sizes[16][2], nsizes = 0, force = 0, quiet = 0;
    for (int i = 1; i < argc; i++) {
        if (!strcmp(argv[i], "--wallpaper") && i + 1 < argc) snprintf(wallpaper, sizeof wallpaper, "%s", argv[++i]);
        else if (!strcmp(argv[i], "--size") && i + 1 < argc && nsizes < 16) {
            if (sscanf(argv[++i], "%dx%d", &sizes[nsizes][0], &sizes[nsizes][1]) == 2 &&
                sizes[nsizes][0] > 0 && sizes[nsizes][1] > 0 && sizes[nsizes][0] <= 16384 && sizes[nsizes][1] <= 16384)
                nsizes++;
            else { fprintf(stderr, "nexa-frost: --size wants WxH, like 1920x1080\n"); return 2; }
        } else if (!strcmp(argv[i], "--force")) force = 1;
        else if (!strcmp(argv[i], "--quiet")) quiet = 1;
        else {
            fprintf(stderr, "usage: nexa-frost [--wallpaper PATH] [--size WxH ...] [--force] [--quiet]\n");
            return 2;
        }
    }
    if (!*wallpaper) wallpaper_path(wallpaper, sizeof wallpaper);
    if (!nsizes) {
        gdk_set_allowed_backends("wayland,x11");
        GdkDisplay *dpy = gdk_init_check(&argc, &argv) ? gdk_display_get_default() : NULL;
        for (int m = 0; dpy && m < gdk_display_get_n_monitors(dpy) && nsizes < 16; m++) {
            GdkRectangle r;
            gdk_monitor_get_geometry(gdk_display_get_monitor(dpy, m), &r);
            int dup = 0;
            for (int k = 0; k < nsizes; k++) dup |= sizes[k][0] == r.width && sizes[k][1] == r.height;
            if (!dup && r.width > 0 && r.height > 0) {
                sizes[nsizes][0] = r.width;
                sizes[nsizes][1] = r.height;
                nsizes++;
            }
        }
        if (!nsizes) {
            fprintf(stderr, "nexa-frost: no screen found; give --size WxH\n");
            return 1;
        }
    }
    struct stat ws;
    if (stat(wallpaper, &ws) != 0) {
        if (!quiet) fprintf(stderr, "nexa-frost: no wallpaper at %s\n", wallpaper);
        return 1;
    }
    GError *err = NULL;
    GdkPixbuf *wall = gdk_pixbuf_new_from_file(wallpaper, &err);
    if (!wall) {
        fprintf(stderr, "nexa-frost: can't read %s: %s\n", wallpaper, err ? err->message : "?");
        return 1;
    }
    if (gdk_pixbuf_get_has_alpha(wall)) {  /* flatten onto black, as the desktop shows it */
        GdkPixbuf *flat = gdk_pixbuf_composite_color_simple(wall, gdk_pixbuf_get_width(wall), gdk_pixbuf_get_height(wall),
                                                            GDK_INTERP_NEAREST, 255, 8, 0, 0);
        g_object_unref(wall);
        wall = flat;
    }
    char current[1024];
    nexa_frost_path(current, sizeof current, 0, 0);
    char *slash = strrchr(current, '/');
    snprintf(slash + 1, sizeof current - (slash + 1 - current), "frost-current.png");
    int written = 0, failed = 0;
    for (int i = 0; i < nsizes; i++) {
        int r = make_frost(wall, ws.st_mtime, sizes[i][0], sizes[i][1], force, i == 0 ? current : NULL);
        if (r < 0) failed = 1;
        written += r > 0;
        if (!quiet && r >= 0) printf("%s frost for %dx%d\n", r ? "made" : "kept", sizes[i][0], sizes[i][1]);
    }
    g_object_unref(wall);
    char css[1100];
    snprintf(css, sizeof css, "%.1000s", current);
    *strrchr(css, '/') = 0;
    strcat(css, "/waybar-frost.css");
    struct stat cs;
    if ((written || stat(css, &cs) != 0) && stat(current, &cs) == 0 && write_bar_css(current) != 0) failed = 1;
    if (written) reload_bar();
    return failed;
}
