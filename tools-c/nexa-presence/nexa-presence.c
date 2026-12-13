/* nexa-presence: shows that Nexa AI is using the screen.
 *
 * While Nexa AI uses an app for you (tools/nexa-screen), this draws, over
 * everything and without ever taking a click or a key:
 *   - a glowing border in the theme's accent colour, and a label at the
 *     top: "Nexa AI is using Settings · Super+Escape to stop";
 *   - Nexa's own pointer (an arrow with a small hexagon, not your mouse
 *     pointer), which glides to each thing before it is pressed, outlines
 *     it, and ripples when it is pressed.
 * With Reduce animations on (gtk-enable-animations off) the pointer jumps
 * and nothing pulses.
 *
 * nexa-screen starts it on first use and talks to it over
 * $XDG_RUNTIME_DIR/nexa-screen/presence.sock (a folder only this user can
 * open), one line per connection, tab-separated, one line back:
 *   show <x> <y> <w> <h> <label>   the border and label, on the monitor at
 *                                   that global position ("ok")
 *   point <x> <y> <w> <h>          glide to that global rectangle (or point,
 *                                   w = h = 0); "done" once it has arrived
 *   tap                            a ripple where the pointer is ("ok")
 *   hide                           off the screen for a screenshot; the
 *                                   pointer keeps its place ("ok", after
 *                                   the compositor has taken it away)
 *   end                            the task is over: everything goes ("ok")
 * It hides itself after 2 minutes without a command, and exits after 10.
 * It reads nothing from the screen and starts nothing. */
#include "motion.h"

#include <gio/gio.h>
#include <gio/gunixsocketaddress.h>
#include <glib/gstdio.h>
#include <gtk-layer-shell/gtk-layer-shell.h>
#include <gtk/gtk.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define HIDE_AFTER_S 120
#define EXIT_AFTER_S 600
#define LABEL_MAX 160

typedef struct { double r, g, b; } rgb;

static struct {
    GtkWidget *win, *area;
    rgb bg, text, muted, accent;
    char label[LABEL_MAX];
    int shown, mapped, animations;
    int ox, oy, ow, oh;              /* the monitor drawn on, global */
    int have_ptr;                    /* the pointer has a place */
    double px, py, fx, fy, tx, ty;   /* now, glide from, glide to (monitor-local) */
    gint64 glide_t0;
    int glide_ms, gliding;
    int have_hi;
    double hx, hy, hw, hh;
    gint64 hi_t0;
    int rippling;
    double rx, ry;
    gint64 ripple_t0;
    GSocketConnection *waiting;      /* answered "done" when the glide ends */
    gint64 last_cmd;
    guint tick;
    char theme_path[600];
    char sock_path[600];
} P;

/* ---------- theme ---------- */

static rgb hexcol(const char *s, rgb fb)
{
    unsigned v;
    if (!s || sscanf(s, "#%6x", &v) != 1) return fb;
    return (rgb){((v >> 16) & 255) / 255.0, ((v >> 8) & 255) / 255.0, (v & 255) / 255.0};
}

static void load_theme(void)
{
    P.bg = hexcol("#080c1e", P.bg);
    P.text = hexcol("#e6ecff", P.text);
    P.muted = hexcol("#8f9bc4", P.muted);
    P.accent = hexcol("#4da3ff", P.accent);
    char *t = NULL;
    if (!g_file_get_contents(P.theme_path, &t, NULL, NULL)) return;
    char **lines = g_strsplit(t, "\n", -1);
    for (char **l = lines; *l; l++) {
        char *eq = strchr(*l, '=');
        if (!eq || **l == '#') continue;
        *eq = 0;
        const char *k = g_strstrip(*l), *v = g_strstrip(eq + 1);
        if (!strcmp(k, "bg")) P.bg = hexcol(v, P.bg);
        else if (!strcmp(k, "text")) P.text = hexcol(v, P.text);
        else if (!strcmp(k, "muted")) P.muted = hexcol(v, P.muted);
        else if (!strcmp(k, "accent")) P.accent = hexcol(v, P.accent);
    }
    g_strfreev(lines);
    g_free(t);
}

static void read_animations(void)
{
    gboolean on = TRUE;
    g_object_get(gtk_settings_get_default(), "gtk-enable-animations", &on, NULL);
    P.animations = on;
}

/* ---------- drawing ---------- */

static double since_ms(gint64 t0) { return (g_get_monotonic_time() - t0) / 1000.0; }

static void rounded(cairo_t *cr, double x, double y, double w, double h, double r)
{
    cairo_new_sub_path(cr);
    cairo_arc(cr, x + w - r, y + r, r, -G_PI / 2, 0);
    cairo_arc(cr, x + w - r, y + h - r, r, 0, G_PI / 2);
    cairo_arc(cr, x + r, y + h - r, r, G_PI / 2, G_PI);
    cairo_arc(cr, x + r, y + r, r, G_PI, 3 * G_PI / 2);
    cairo_close_path(cr);
}

static void hexagon(cairo_t *cr, double cx, double cy, double r)
{
    for (int i = 0; i < 6; i++) {
        double a = G_PI / 3 * i - G_PI / 2;
        if (i == 0) cairo_move_to(cr, cx + r * cos(a), cy + r * sin(a));
        else cairo_line_to(cr, cx + r * cos(a), cy + r * sin(a));
    }
    cairo_close_path(cr);
}

static void draw_border(cairo_t *cr, int w, int h)
{
    double pulse = P.animations ? 0.8 + 0.2 * sin(g_get_monotonic_time() / 1e6 * 2 * G_PI / 2.4) : 1.0;
    static const double width[] = {10, 6, 3}, alpha[] = {0.10, 0.22, 0.9};
    for (int i = 0; i < 3; i++) {
        cairo_set_line_width(cr, width[i]);
        cairo_set_source_rgba(cr, P.accent.r, P.accent.g, P.accent.b, alpha[i] * pulse);
        cairo_rectangle(cr, width[i] / 2, width[i] / 2, w - width[i], h - width[i]);
        cairo_stroke(cr);
    }
}

static void draw_label(cairo_t *cr, int w)
{
    const char *tail = "  \xc2\xb7  Super+Escape to stop";
    char *all = g_strconcat(P.label, tail, NULL);
    PangoLayout *lay = gtk_widget_create_pango_layout(P.area, NULL);
    PangoFontDescription *fd = pango_font_description_from_string("Sans 10");
    pango_layout_set_font_description(lay, fd);
    pango_layout_set_text(lay, all, -1);   /* plain text: an app's title can't add markup */
    PangoAttrList *at = pango_attr_list_new();
    PangoAttribute *bold = pango_attr_weight_new(PANGO_WEIGHT_SEMIBOLD);
    bold->start_index = 0;
    bold->end_index = strlen(P.label);
    pango_attr_list_insert(at, bold);
    PangoAttribute *dim = pango_attr_foreground_new(P.muted.r * 65535, P.muted.g * 65535, P.muted.b * 65535);
    dim->start_index = strlen(P.label);
    dim->end_index = strlen(all);
    pango_attr_list_insert(at, dim);
    pango_layout_set_attributes(lay, at);
    int tw, th;
    pango_layout_get_pixel_size(lay, &tw, &th);
    double pw = tw + 48, ph = th + 14, x = (w - pw) / 2, y = 16;
    rounded(cr, x, y, pw, ph, ph / 2);
    cairo_set_source_rgba(cr, P.bg.r, P.bg.g, P.bg.b, 0.92);
    cairo_fill_preserve(cr);
    cairo_set_line_width(cr, 1.2);
    cairo_set_source_rgba(cr, P.accent.r, P.accent.g, P.accent.b, 0.9);
    cairo_stroke(cr);
    hexagon(cr, x + 18, y + ph / 2, 6);
    cairo_set_line_width(cr, 1.6);
    cairo_stroke(cr);
    cairo_set_source_rgb(cr, P.text.r, P.text.g, P.text.b);
    cairo_move_to(cr, x + 32, y + 7);
    pango_cairo_show_layout(cr, lay);
    pango_attr_list_unref(at);
    pango_font_description_free(fd);
    g_object_unref(lay);
    g_free(all);
}

static void draw_highlight(cairo_t *cr)
{
    double a = P.animations ? fmin(1, since_ms(P.hi_t0) / 150) : 1;
    rounded(cr, P.hx - 4, P.hy - 4, P.hw + 8, P.hh + 8, 7);
    cairo_set_source_rgba(cr, P.accent.r, P.accent.g, P.accent.b, 0.12 * a);
    cairo_fill_preserve(cr);
    cairo_set_line_width(cr, 2.5);
    cairo_set_source_rgba(cr, P.accent.r, P.accent.g, P.accent.b, 0.95 * a);
    cairo_stroke(cr);
}

static void draw_ripple(cairo_t *cr)
{
    double t = since_ms(P.ripple_t0) / 420;
    if (t >= 1) return;
    cairo_arc(cr, P.rx, P.ry, 6 + 26 * ease(t), 0, 2 * G_PI);
    cairo_set_line_width(cr, 3);
    cairo_set_source_rgba(cr, P.accent.r, P.accent.g, P.accent.b, 0.7 * (1 - t));
    cairo_stroke(cr);
}

static void draw_pointer(cairo_t *cr)
{
    static const double arrow[][2] = {{0, 0}, {0, 19}, {5, 14.5}, {8.5, 22}, {11.5, 20.8}, {8, 13.5}, {14.5, 13.5}};
    for (int pass = 0; pass < 2; pass++) {
        double dx = pass ? 0 : 1.2, dy = pass ? 0 : 1.8;
        for (int i = 0; i < 7; i++) {
            double x = P.px + arrow[i][0] + dx, y = P.py + arrow[i][1] + dy;
            if (i == 0) cairo_move_to(cr, x, y); else cairo_line_to(cr, x, y);
        }
        cairo_close_path(cr);
        if (!pass) {
            cairo_set_source_rgba(cr, 0, 0, 0, 0.35);
            cairo_fill(cr);
        } else {
            cairo_set_source_rgb(cr, P.accent.r, P.accent.g, P.accent.b);
            cairo_fill_preserve(cr);
            cairo_set_line_width(cr, 1.5);
            cairo_set_source_rgb(cr, 1, 1, 1);
            cairo_stroke(cr);
        }
    }
    hexagon(cr, P.px + 17, P.py + 22, 5.5);
    cairo_set_source_rgba(cr, P.bg.r, P.bg.g, P.bg.b, 0.95);
    cairo_fill_preserve(cr);
    cairo_set_line_width(cr, 1.5);
    cairo_set_source_rgb(cr, P.accent.r, P.accent.g, P.accent.b);
    cairo_stroke(cr);
}

static gboolean draw(GtkWidget *w, cairo_t *cr, gpointer d)
{
    cairo_set_operator(cr, CAIRO_OPERATOR_SOURCE);
    cairo_set_source_rgba(cr, 0, 0, 0, 0);
    cairo_paint(cr);
    cairo_set_operator(cr, CAIRO_OPERATOR_OVER);
    if (!P.shown) return TRUE;
    int ww = gtk_widget_get_allocated_width(w), hh = gtk_widget_get_allocated_height(w);
    draw_border(cr, ww, hh);
    if (P.label[0]) draw_label(cr, ww);
    if (P.have_hi) draw_highlight(cr);
    if (P.rippling) draw_ripple(cr);
    if (P.have_ptr) draw_pointer(cr);
    return TRUE;
}

/* ---------- the window: a click-through layer over everything ---------- */

static void pass_input_through(GtkWidget *w, gpointer d)
{
    cairo_region_t *none = cairo_region_create();
    gdk_window_input_shape_combine_region(gtk_widget_get_window(w), none, 0, 0);
    cairo_region_destroy(none);
}

static GdkMonitor *monitor_at(int x, int y)
{
    GdkDisplay *dpy = gdk_display_get_default();
    for (int i = 0; i < gdk_display_get_n_monitors(dpy); i++) {
        GdkMonitor *m = gdk_display_get_monitor(dpy, i);
        GdkRectangle g;
        gdk_monitor_get_geometry(m, &g);
        if (x >= g.x && x < g.x + g.width && y >= g.y && y < g.y + g.height) return m;
    }
    return NULL;
}

static void map_on(int ox, int oy)
{
    GdkMonitor *m = monitor_at(ox, oy);
    if (P.mapped && m && gtk_layer_get_monitor(GTK_WINDOW(P.win)) == m) return;
    if (P.mapped) gtk_widget_hide(P.win);
    gtk_layer_set_monitor(GTK_WINDOW(P.win), m);   /* NULL: the compositor's choice */
    gtk_widget_show_all(P.win);
    pass_input_through(P.win, NULL);
    P.mapped = 1;
}

/* ---------- animation ---------- */

static void reply(GSocketConnection *c, const char *text)
{
    if (!c) return;
    GOutputStream *out = g_io_stream_get_output_stream(G_IO_STREAM(c));
    char line[64];
    snprintf(line, sizeof line, "%s\n", text);
    g_output_stream_write_all(out, line, strlen(line), NULL, NULL, NULL);
    g_io_stream_close(G_IO_STREAM(c), NULL, NULL);
    g_object_unref(c);
}

static gboolean on_tick(GtkWidget *w, GdkFrameClock *fc, gpointer d)
{
    if (P.gliding) {
        double t = P.animations ? since_ms(P.glide_t0) / P.glide_ms : 1;
        glide_at(P.fx, P.fy, P.tx, P.ty, fmin(t, 1), &P.px, &P.py);
        if (t >= 1) {
            P.gliding = 0;
            reply(P.waiting, "done");
            P.waiting = NULL;
        }
    }
    if (P.rippling && since_ms(P.ripple_t0) >= 420) P.rippling = 0;
    gtk_widget_queue_draw(P.area);
    /* Keep ticking while something moves (the border pulses while shown). */
    if (P.gliding || P.rippling || (P.shown && P.animations)) return G_SOURCE_CONTINUE;
    P.tick = 0;
    return G_SOURCE_REMOVE;
}

static void animate(void)
{
    if (!P.tick) P.tick = gtk_widget_add_tick_callback(P.area, on_tick, NULL, NULL);
    gtk_widget_queue_draw(P.area);
}

/* ---------- commands ---------- */

static int nums(char **f, int n, int *out)
{
    for (int i = 0; i < n; i++) {
        if (!f[i]) return 0;
        char *end;
        long v = strtol(f[i], &end, 10);
        if (*end || v < -100000 || v > 100000) return 0;
        out[i] = (int)v;
    }
    return 1;
}

static gboolean answer_later(gpointer c)
{
    reply(c, "ok");
    return G_SOURCE_REMOVE;
}

/* Returns 1 when it answered (or will answer) itself. */
static int command(char *line, GSocketConnection *c)
{
    P.last_cmd = g_get_monotonic_time();
    char **f = g_strsplit(g_strchomp(line), "\t", 7);
    int v[4], done = 0;
    if (!strcmp(f[0], "show")) {
        if (nums(f + 1, 4, v)) {
            P.ox = v[0], P.oy = v[1], P.ow = v[2], P.oh = v[3];
            const char *label = f[5] && g_utf8_validate(f[5], -1, NULL) ? f[5] : "Nexa AI is using the screen";
            /* At most LABEL_MAX / 4 - 1 characters: always fits, with its end. */
            g_utf8_strncpy(P.label, label, MIN(g_utf8_strlen(label, -1), LABEL_MAX / 4 - 1));
            P.shown = 1;
            map_on(P.ox, P.oy);
            animate();
        }
    } else if (!strcmp(f[0], "point")) {
        int lx, ly, lw, lh;
        if (P.shown && nums(f + 1, 4, v) && to_local(P.ox, P.oy, P.ow, P.oh, v[0], v[1], v[2], v[3], &lx, &ly, &lw, &lh)) {
            P.have_hi = v[2] > 0 && v[3] > 0;
            P.hx = lx, P.hy = ly, P.hw = lw, P.hh = lh;
            P.hi_t0 = g_get_monotonic_time();
            double tx = lx + lw / 2.0, ty = ly + lh / 2.0;
            if (!P.have_ptr) {   /* the first time: from just under the label */
                P.px = P.ow / 2.0;
                P.py = 64;
                P.have_ptr = 1;
            }
            P.fx = P.px, P.fy = P.py, P.tx = tx, P.ty = ty;
            P.glide_ms = glide_ms(hypot(tx - P.px, ty - P.py));
            P.glide_t0 = g_get_monotonic_time();
            P.gliding = 1;
            if (P.waiting) reply(P.waiting, "done");   /* an older glide: answered now */
            P.waiting = g_object_ref(c);
            animate();
            done = 1;
        }
    } else if (!strcmp(f[0], "tap")) {
        if (P.have_ptr && P.animations) {
            P.rippling = 1;
            P.rx = P.px, P.ry = P.py;
            P.ripple_t0 = g_get_monotonic_time();
            animate();
        }
    } else if (!strcmp(f[0], "hide") || !strcmp(f[0], "end")) {
        int end = !strcmp(f[0], "end");
        P.shown = 0;
        P.have_hi = 0;
        P.rippling = 0;
        if (end) P.have_ptr = 0;
        if (P.waiting) { reply(P.waiting, "done"); P.waiting = NULL; }
        if (P.mapped) {
            gtk_widget_hide(P.win);
            P.mapped = 0;
            /* Answered once the compositor has taken the surface away, so a
             * screenshot taken next doesn't show it. */
            gdk_display_sync(gdk_display_get_default());
            g_timeout_add(80, answer_later, g_object_ref(c));
            done = 1;
        }
    } else if (strcmp(f[0], "ping")) {
        reply(g_object_ref(c), "error unknown command");
        done = 1;
    }
    g_strfreev(f);
    return done;
}

static void on_line(GObject *src, GAsyncResult *res, gpointer c)
{
    char *line = g_data_input_stream_read_line_finish(G_DATA_INPUT_STREAM(src), res, NULL, NULL);
    if (line && strlen(line) < 1024) {
        if (!command(line, c)) reply(g_object_ref(c), "ok");
    }
    g_free(line);
    g_object_unref(src);
    g_object_unref(c);
}

static gboolean on_incoming(GSocketService *s, GSocketConnection *c, GObject *src, gpointer d)
{
    GDataInputStream *in = g_data_input_stream_new(g_io_stream_get_input_stream(G_IO_STREAM(c)));
    g_data_input_stream_read_line_async(in, G_PRIORITY_DEFAULT, NULL, on_line, g_object_ref(c));
    return TRUE;
}

static gboolean on_idle_check(gpointer d)
{
    double idle = (g_get_monotonic_time() - P.last_cmd) / 1e6;
    if (P.shown && idle > HIDE_AFTER_S) {
        P.shown = P.have_ptr = P.have_hi = 0;
        if (P.mapped) { gtk_widget_hide(P.win); P.mapped = 0; }
    }
    if (!P.shown && idle > EXIT_AFTER_S) gtk_main_quit();
    return G_SOURCE_CONTINUE;
}

static void on_theme(GFileMonitor *m, GFile *f, GFile *o, GFileMonitorEvent e, gpointer d)
{
    load_theme();
    if (P.area) gtk_widget_queue_draw(P.area);
}

static void on_anim(GObject *o, GParamSpec *p, gpointer d) { read_animations(); }

int main(int argc, char **argv)
{
    const char *run = g_getenv("XDG_RUNTIME_DIR");
    if (!run || !*run) {
        fprintf(stderr, "nexa-presence: XDG_RUNTIME_DIR is not set\n");
        return 1;
    }
    char dir[520];
    snprintf(dir, sizeof dir, "%s/nexa-screen", run);
    g_mkdir_with_parents(dir, 0700);
    snprintf(P.sock_path, sizeof P.sock_path, "%s/presence.sock", dir);

    /* One at a time: if one answers, it is already showing. */
    GSocketClient *probe = g_socket_client_new();
    GSocketAddress *addr = g_unix_socket_address_new(P.sock_path);
    GSocketConnection *other = g_socket_client_connect(probe, G_SOCKET_CONNECTABLE(addr), NULL, NULL);
    g_object_unref(probe);
    if (other) {
        g_object_unref(other);
        g_object_unref(addr);
        return 0;
    }
    g_unlink(P.sock_path);

    gtk_init(&argc, &argv);
    if (!gtk_layer_is_supported()) {
        fprintf(stderr, "nexa-presence: this desktop has no layer-shell; nothing to show\n");
        return 1;
    }
    const char *cfg = g_getenv("XDG_CONFIG_HOME");
    if (cfg && *cfg) snprintf(P.theme_path, sizeof P.theme_path, "%s/nexa/lock.conf", cfg);
    else snprintf(P.theme_path, sizeof P.theme_path, "%s/.config/nexa/lock.conf", g_get_home_dir());
    load_theme();
    read_animations();

    P.win = gtk_window_new(GTK_WINDOW_TOPLEVEL);
    gtk_window_set_title(GTK_WINDOW(P.win), "Nexa AI is using the screen");
    GdkVisual *vis = gdk_screen_get_rgba_visual(gtk_widget_get_screen(P.win));
    if (vis) gtk_widget_set_visual(P.win, vis);
    gtk_widget_set_app_paintable(P.win, TRUE);
    gtk_layer_init_for_window(GTK_WINDOW(P.win));
    /* Not "nexa-*": Hyprland blurs those layers, and this one covers the screen. */
    gtk_layer_set_namespace(GTK_WINDOW(P.win), "assistant-presence");
    gtk_layer_set_layer(GTK_WINDOW(P.win), GTK_LAYER_SHELL_LAYER_OVERLAY);
    for (int e = 0; e < GTK_LAYER_SHELL_EDGE_ENTRY_NUMBER; e++) gtk_layer_set_anchor(GTK_WINDOW(P.win), e, TRUE);
    gtk_layer_set_exclusive_zone(GTK_WINDOW(P.win), -1);   /* over bars and docks too */
    gtk_layer_set_keyboard_mode(GTK_WINDOW(P.win), GTK_LAYER_SHELL_KEYBOARD_MODE_NONE);
    P.area = gtk_drawing_area_new();
    g_signal_connect(P.area, "draw", G_CALLBACK(draw), NULL);
    g_signal_connect(P.win, "realize", G_CALLBACK(pass_input_through), NULL);
    gtk_container_add(GTK_CONTAINER(P.win), P.area);

    GError *err = NULL;
    GSocketService *svc = g_socket_service_new();
    if (!g_socket_listener_add_address(G_SOCKET_LISTENER(svc), addr, G_SOCKET_TYPE_STREAM, G_SOCKET_PROTOCOL_DEFAULT,
                                       NULL, NULL, &err)) {
        fprintf(stderr, "nexa-presence: %s\n", err->message);
        return 1;
    }
    g_chmod(P.sock_path, 0600);
    g_object_unref(addr);
    g_signal_connect(svc, "incoming", G_CALLBACK(on_incoming), NULL);
    g_socket_service_start(svc);

    GFile *tf = g_file_new_for_path(P.theme_path);
    GFileMonitor *tm = g_file_monitor_file(tf, G_FILE_MONITOR_NONE, NULL, NULL);
    if (tm) g_signal_connect(tm, "changed", G_CALLBACK(on_theme), NULL);
    g_signal_connect(gtk_settings_get_default(), "notify::gtk-enable-animations", G_CALLBACK(on_anim), NULL);
    P.last_cmd = g_get_monotonic_time();
    g_timeout_add_seconds(5, on_idle_check, NULL);
    gtk_main();
    g_unlink(P.sock_path);
    return 0;
}
