/* nexa-hive: NexaOS's home on a phone (nexa-desktop starts it instead of
 * the bar, Orbit, Deck and Signals when the screen is a phone's). Design:
 * docs/MOBILE_PLAN.md, section 3. It shares nothing visible with the PC's
 * desktop on purpose.
 *
 *   Home     the clock over the apps, in straight rows with their names, that scroll;
 *            the sky behind it follows the hour. Hold a tile: keep the app
 *            at the top, or close it.
 *   Line     the status line at the top. Pull it down: the sheet.
 *   Sheet    quick settings as hexagons, volume, brightness, notifications.
 *   Cell     the half hexagon at the bottom. Tap: home. Drag up: open
 *            apps. Drag sideways: the app before / after. Hold: Nexa AI.
 *   Open     the open apps as cards: tap one, or throw it up to close it.
 *   Banner   a notification, for as long as nexa-signald says.
 *
 * Every app has a workspace of its own; home is a workspace with nothing on
 * it. Five layer-shell surfaces, drawn with cairo.
 *
 * NEXA_HIVE_STATE=<file>: write what is shown there as JSON (for tests).
 * NEXA_HIVE_HOUR=<0-23>: the sky of that hour (tests, pictures). */
#include <dirent.h>
#include <gio/gdesktopappinfo.h>
#include <gio/gunixsocketaddress.h>
#include <gtk-layer-shell.h>
#include <gtk/gtk.h>
#include <math.h>
#include <signal.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/prctl.h>
#include <time.h>
#include <unistd.h>

#include "../nexa-deck/model.h"
#include "glass.h"
#include "json.h"
#include "model.h"
#include "sky.h"
#include "thumbs.h"
#include "wm.h"

#define MAX_APPS 160
#define MAX_NOTES 30
#define LINE_H 26      /* in units: a unit is 1/360 of the screen's width */
#define CELL_H 28
#define HOLD_MS 480
#define SLOP 8.0       /* units a finger may move and still tap */
#define SPLASH_S 90.0  /* an app that hasn't come by then isn't coming */

typedef struct { double r, g, b; } rgb;

struct app {
    char id[128], name[80];
    GDesktopAppInfo *info;
    cairo_surface_t *glyph;   /* white, square */
    rgb top, bottom;
    int own_icon;             /* a picture, not a glyph */
    int first;                /* kept at the top */
    int open;                 /* windows */
    double press;             /* 0..1, shown pressed */
};

enum { NONE_, HOME, LINE, CELL, SHEET, BANNER };
enum { S_CLOSED, S_PULL, S_OPEN };   /* what the sheet surface shows */
enum { T_WIFI, T_BT, T_QUIET, T_MUTE, T_SETTINGS, T_LOCK, T_POWER, NTOGGLES };

static struct {
    GtkWidget *home, *line, *cell, *sheet, *banner;          /* windows */
    GtkWidget *ahome, *aline, *acell, *asheet, *abanner;     /* their areas */
    double W, H, U;
    struct app app[MAX_APPS];
    int napp, shown[MAX_APPS], nshown;   /* after the search */
    char first[MAX_APPS][128];
    int nfirst;
    struct grid grid;
    int across;                          /* the tile size chosen: 3, 4 or 5 in a row */
    double grid_top;
    nexa_spring scroll;
    double fling;
    struct wm_win win[WM_MAX_WIN];
    int nwin, ws, front;                 /* front: index in win, -1 = home */
    unsigned long recent[WM_MAX_WIN];    /* window ids, last in front first */
    int nrecent;
    cairo_surface_t *sky;
    int sky_kind;
    int animations;
    /* a start being shown */
    int start_app, start_ws;
    double start_at;
    nexa_spring start_grow;
    double start_x, start_y;
    /* the tile being held */
    int menu_app;
    /* search */
    int searching;
    char query[64];
    /* the finger */
    int on, moved, held, drag_axis;
    double x0, y0, x, y, vx, vy, t_last, t_down;
    guint hold_id;
    int down_app, down_card, down_note;
    nexa_spring cell_pull;               /* how far the Cell is stretched */
    /* sheet / open apps */
    int mode;
    nexa_spring pull;                    /* 0 hidden .. 1 down */
    double pull_from, sheet_scroll, note_dx;
    nexa_spring cards, lift;             /* which card is in the middle; the one being thrown */
    int lift_card;
    int power_open;
    int lit[NTOGGLES], have[NTOGGLES];
    char wifi_path[200], bt_path[200];
    int volume, muted, bright;           /* percent; bright -1: no backlight */
    int slider;                          /* 1 volume, 2 brightness: being dragged */
    guint slider_id;
    struct note note[MAX_NOTES];
    int nnote, cleared;
    int gone[MAX_NOTES], ngone;          /* thrown away one by one: signald's history still has them */
    /* banner */
    struct { unsigned id; char app[80], desktop[140], summary[260], body[400]; int def; } sig;
    nexa_spring banner_y;
    GSocketConnection *conn;
    GDataInputStream *in;
    /* status */
    struct battery bat;
    int have_bat, net_wifi, net_wired, net_bars, quiet;
    int keyboard;                        /* the on-screen one is up */
    GPid kbd_pid;
    int kbd_starts;
    guint anim_id;
    double anim_at;
    int ev_fd;
    GDBusConnection *sys;
    char conf_path[600], size_path[600];
    char kbd_size, kbd_layers[96];       /* the keyboard as chosen: s, m or l; its layouts */
} V = {.front = -1, .start_app = -1, .menu_app = -1, .down_app = -1, .down_card = -1, .down_note = -1, .lift_card = -1, .ev_fd = -1, .bright = -1, .sky_kind = -1};

static const rgb WHITE = {1, 1, 1}, INK = {0.09, 0.06, 0.16};
static const rgb CORAL = {1.0, 0.45, 0.36}, CORAL2 = {0.93, 0.27, 0.48};

static void start_anim(void);
static void refresh(void);
static void write_state(void);
static void read_status(void);
static void show_sheet(int mode);
static void go_home(void);

static double now_s(void) { return g_get_monotonic_time() / 1e6; }
static double clamp(double v, double a, double b) { return v < a ? a : v > b ? b : v; }
static rgb mix(rgb a, rgb b, double t) { return (rgb){a.r + (b.r - a.r) * t, a.g + (b.g - a.g) * t, a.b + (b.b - a.b) * t}; }
static rgb hex(unsigned v) { return (rgb){((v >> 16) & 255) / 255.0, ((v >> 8) & 255) / 255.0, (v & 255) / 255.0}; }
static void ink(cairo_t *cr, rgb c, double a) { cairo_set_source_rgba(cr, c.r, c.g, c.b, a); }

static void redraw(GtkWidget *w) { if (w) gtk_widget_queue_draw(w); }
static void redraw_all(void)
{
    redraw(V.ahome);
    redraw(V.aline);
    redraw(V.acell);
    redraw(V.asheet);
}

static void spawn(const char *const *argv)
{
    g_spawn_async(NULL, (gchar **)argv, NULL, G_SPAWN_SEARCH_PATH | G_SPAWN_STDOUT_TO_DEV_NULL | G_SPAWN_STDERR_TO_DEV_NULL, NULL, NULL, NULL, NULL);
}

/* ---------- drawing ---------- */

/* A pointy-top hexagon with rounded corners. */
static void hexagon(cairo_t *cr, double cx, double cy, double r, double round)
{
    double px[6], py[6];
    for (int i = 0; i < 6; i++) {
        double a = -G_PI / 2 + i * G_PI / 3;
        px[i] = cx + r * cos(a);
        py[i] = cy + r * sin(a);
    }
    cairo_new_path(cr);
    for (int i = 0; i < 6; i++) {
        int p = (i + 5) % 6, n = (i + 1) % 6;
        double k = clamp(round / r, 0, 0.5);
        double ax = px[i] + (px[p] - px[i]) * k, ay = py[i] + (py[p] - py[i]) * k;
        double bx = px[i] + (px[n] - px[i]) * k, by = py[i] + (py[n] - py[i]) * k;
        if (i == 0) cairo_move_to(cr, ax, ay); else cairo_line_to(cr, ax, ay);
        cairo_curve_to(cr, ax + (px[i] - ax) * 0.6, ay + (py[i] - ay) * 0.6, bx + (px[i] - bx) * 0.6, by + (py[i] - by) * 0.6, bx, by);
    }
    cairo_close_path(cr);
}

static void pill(cairo_t *cr, double x, double y, double w, double h, double r)
{
    r = fmin(r, fmin(w, h) / 2);
    cairo_new_path(cr);
    cairo_arc(cr, x + w - r, y + r, r, -G_PI / 2, 0);
    cairo_arc(cr, x + w - r, y + h - r, r, 0, G_PI / 2);
    cairo_arc(cr, x + r, y + h - r, r, G_PI / 2, G_PI);
    cairo_arc(cr, x + r, y + r, r, G_PI, 1.5 * G_PI);
    cairo_close_path(cr);
}

/* align 0 left, 1 centre, 2 right; y = the middle of the line. Returns the
 * width; max_w > 0 cuts with "...", lines > 1 wraps (y = the top then). */
static double text_box(cairo_t *cr, const char *font, double size, const char *s, double x, double y, int align, double max_w, int lines, rgb c, double a)
{
    PangoLayout *l = pango_cairo_create_layout(cr);
    PangoFontDescription *d = pango_font_description_from_string(font);
    pango_font_description_set_absolute_size(d, size * PANGO_SCALE);
    pango_layout_set_font_description(l, d);
    pango_font_description_free(d);
    pango_layout_set_text(l, s, -1);
    if (max_w > 0) {
        pango_layout_set_width(l, (int)(max_w * PANGO_SCALE));
        pango_layout_set_ellipsize(l, PANGO_ELLIPSIZE_END);
        if (lines > 1) {
            pango_layout_set_wrap(l, PANGO_WRAP_WORD_CHAR);
            pango_layout_set_height(l, -lines);
        }
    }
    int w, h;
    pango_layout_get_pixel_size(l, &w, &h);
    if (cr && a > 0) {
        ink(cr, c, a);
        cairo_move_to(cr, x - (align == 1 ? w / 2.0 : align == 2 ? w : 0), lines > 1 ? y : y - h / 2.0);
        pango_cairo_show_layout(cr, l);
    }
    g_object_unref(l);
    return lines > 1 ? h : w;
}
static double text(cairo_t *cr, const char *font, double size, const char *s, double x, double y, int align, rgb c, double a)
{
    return text_box(cr, font, size, s, x, y, align, 0, 1, c, a);
}

static int sky_now(void)
{
    return nexa_sky_now();
}

static void paint_sky(cairo_t *cr)
{
    int kind = sky_now(), w = (int)V.W, h = (int)V.H;
    if (w <= 0 || h <= 0) return;
    if (V.sky && (kind != V.sky_kind || cairo_image_surface_get_width(V.sky) != w / 4)) {
        cairo_surface_destroy(V.sky);
        V.sky = NULL;
    }
    if (!V.sky) V.sky = nexa_sky(kind, w / 4, h / 4);  /* it has no edges to lose */
    V.sky_kind = kind;
    cairo_save(cr);
    cairo_scale(cr, V.W / cairo_image_surface_get_width(V.sky), V.H / cairo_image_surface_get_height(V.sky));
    cairo_set_source_surface(cr, V.sky, 0, 0);
    cairo_pattern_set_extend(cairo_get_source(cr), CAIRO_EXTEND_PAD);
    cairo_paint(cr);
    cairo_restore(cr);
}

/* ---------- apps ---------- */

static int glyph_px(void) { return (int)(V.grid.r * 0.88 + 0.5); }
/* Pixels to a unit: glyphs are drawn once, and must stay sharp on a dense screen. */
static int dense(void) { return V.ahome ? gtk_widget_get_scale_factor(V.ahome) : 1; }

/* The glyph and colours of an icon name; NULL glyph if there's no file. */
static void load_glyph(struct app *a, const char *icon_name)
{
    int k2 = dense(), px = glyph_px() * k2;
    GtkIconTheme *theme = gtk_icon_theme_get_default();
    GtkIconInfo *ii = NULL;
    const char *file = NULL;
    if (icon_name[0] == '/') file = icon_name;
    else if ((ii = gtk_icon_theme_lookup_icon(theme, icon_name, 128, 0))) file = gtk_icon_info_get_filename(ii);
    if (a->glyph) cairo_surface_destroy(a->glyph);
    a->glyph = NULL;
    a->own_icon = 0;
    /* A colour of its own for an app without a NexaHexa icon. */
    static const unsigned spare[6][2] = {{0x5ac8c0, 0x2a7d92}, {0xf2a65a, 0xc8553d}, {0x9d8bff, 0x5b4ad0}, {0xff8fa3, 0xc43d6b}, {0x8fd16a, 0x3f8f4f}, {0x7fb2ff, 0x3a62c8}};
    unsigned k = g_str_hash(a->id) % 6, top = spare[k][0], bottom = spare[k][1];
    GdkPixbuf *p = NULL;
    char *svg = NULL;
    gsize n = 0;
    if (file && g_str_has_suffix(file, ".svg") && g_file_get_contents(file, &svg, &n, NULL) && n < 65536) {
        char *only = g_malloc(n + 1);
        if (glyph_svg(svg, only, n + 1, &top, &bottom) == 0) {
            GInputStream *s = g_memory_input_stream_new_from_data(only, (gssize)strlen(only), NULL);
            /* The glyph is the middle half of the icon's square. */
            p = gdk_pixbuf_new_from_stream_at_scale(s, (int)(px * 1.94), (int)(px * 1.94), TRUE, NULL, NULL);
            g_object_unref(s);
        }
        g_free(only);
    }
    g_free(svg);
    if (!p) {
        a->own_icon = 1;
        if (file) p = gdk_pixbuf_new_from_file_at_scale(file, px, px, TRUE, NULL);
    }
    if (ii) g_object_unref(ii);
    if (p) {
        a->glyph = gdk_cairo_surface_create_from_pixbuf(p, k2, NULL);
        g_object_unref(p);
    }
    a->top = hex(top);
    a->bottom = hex(bottom);
}

static int by_place(const void *pa, const void *pb)
{
    const struct app *a = pa, *b = pb;
    if (a->first != b->first) return !a->first ? 1 : !b->first ? -1 : a->first - b->first;
    return g_ascii_strcasecmp(a->name, b->name);
}

static void apply_search(void)
{
    int score[MAX_APPS];
    V.nshown = 0;
    for (int i = 0; i < V.napp; i++) {
        int s = V.searching ? search_score(V.app[i].name, V.query) : 1, at = V.nshown;
        if (!s) continue;
        while (at > 0 && score[at - 1] < s) {
            score[at] = score[at - 1];
            V.shown[at] = V.shown[at - 1];
            at--;
        }
        score[at] = s;
        V.shown[at] = i;
        V.nshown++;
    }
}

static void count_open(void);

static void load_first(void)
{
    static const char *const start[] = {"nexa-phone", "nexa-messages", "nexa-contacts", "nexa-browser",
                                        "nexa-camera", "nexa-viewer", "nexa-clock", "nexa-calendar",
                                        "nexa-ai", "nexa-weather", "nexa-music", "nexa-files",
                                        "nexa-notes", "nexa-recorder", "nexa-calc", "nexa-settings", "nexa-store"};
    char *t = NULL;
    V.nfirst = 0;
    if (g_file_get_contents(V.conf_path, &t, NULL, NULL)) {
        char **l = g_strsplit_set(t, "\n", -1);
        for (char **p = l; *p && V.nfirst < MAX_APPS; p++)
            if (**p && **p != '#' && strlen(*p) < 128) snprintf(V.first[V.nfirst++], 128, "%s", *p);
        g_strfreev(l);
        g_free(t);
        return;
    }
    for (size_t i = 0; i < G_N_ELEMENTS(start); i++) snprintf(V.first[V.nfirst++], 128, "%s", start[i]);
}

static void save_first(void)
{
    GString *s = g_string_new("# The apps at the top of the phone's home, one id a line.\n");
    for (int i = 0; i < V.nfirst; i++) g_string_append_printf(s, "%s\n", V.first[i]);
    char *dir = g_path_get_dirname(V.conf_path);
    g_mkdir_with_parents(dir, 0700);
    g_file_set_contents(V.conf_path, s->str, (gssize)s->len, NULL);
    g_free(dir);
    g_string_free(s, TRUE);
}

static void load_apps(void)
{
    for (int i = 0; i < V.napp; i++) {
        if (V.app[i].info) g_object_unref(V.app[i].info);
        if (V.app[i].glyph) cairo_surface_destroy(V.app[i].glyph);
    }
    memset(V.app, 0, sizeof V.app);
    V.napp = 0;
    GList *all = g_app_info_get_all();
    for (GList *l = all; l && V.napp < MAX_APPS; l = l->next) {
        GAppInfo *gi = l->data;
        const char *id = g_app_info_get_id(gi);
        if (!id || !G_IS_DESKTOP_APP_INFO(gi) || !g_str_has_suffix(id, ".desktop") || strlen(id) >= 128 || !g_app_info_should_show(gi)) continue;
        struct app *a = &V.app[V.napp];
        snprintf(a->id, sizeof a->id, "%.*s", (int)strlen(id) - 8, id);
        if (tile_hidden(a->id)) continue;
        tile_name(a->id, g_app_info_get_name(gi), a->name, sizeof a->name);
        utf8_cut(a->name);
        a->info = g_object_ref(G_DESKTOP_APP_INFO(gi));
        for (int f = 0; f < V.nfirst; f++)
            if (!strcmp(V.first[f], a->id)) a->first = f + 1;
        GIcon *ic = g_app_info_get_icon(gi);
        char *in = ic ? g_icon_to_string(ic) : NULL;
        load_glyph(a, tile_icon(a->id, in));
        g_free(in);
        V.napp++;
    }
    g_list_free_full(all, g_object_unref);
    qsort(V.app, (size_t)V.napp, sizeof V.app[0], by_place);
    V.start_app = V.menu_app = V.down_app = -1;
    count_open();
    apply_search();
    redraw(V.ahome);
}

static gboolean load_apps_later(gpointer d) { load_apps(); return G_SOURCE_REMOVE; }
static void on_apps_changed(GAppInfoMonitor *m, gpointer d)
{
    static guint id;
    if (id && g_main_context_find_source_by_id(NULL, id)) g_source_remove(id);
    id = g_timeout_add(400, load_apps_later, NULL);
}

/* The tile a window belongs to, or -1. */
static int app_of(const char *app_id)
{
    char store[160];
    snprintf(store, sizeof store, "nexa-%s", app_id);
    for (int i = 0; i < V.napp; i++) {
        const char *wm = V.app[i].info ? g_desktop_app_info_get_startup_wm_class(V.app[i].info) : NULL;
        if (!g_ascii_strcasecmp(V.app[i].id, app_id) || (wm && !g_ascii_strcasecmp(wm, app_id)) || !strcmp(V.app[i].id, store) ||
            (g_str_has_suffix(V.app[i].id, ".foot") && !strcmp(app_id, "foot")))
            return i;
    }
    return -1;
}

static void count_open(void)
{
    for (int i = 0; i < V.napp; i++) V.app[i].open = 0;
    for (int w = 0; w < V.nwin; w++) {
        int i = app_of(V.win[w].app_id);
        if (i >= 0) V.app[i].open++;
    }
}

/* ---------- windows ---------- */

static int win_by_id(unsigned long id)
{
    for (int w = 0; w < V.nwin; w++)
        if (V.win[w].id == id) return w;
    return -1;
}

static void refresh(void)
{
    static struct wm_win now[WM_MAX_WIN];
    int n = wm_windows(now, WM_MAX_WIN), ws = wm_workspace();
    if (n < 0) return;
    /* Every app has its own workspace: one that opened beside another moves
     * to a free one, and is shown there. */
    for (int i = 0; i < n; i++) {
        if (win_by_id(now[i].id) >= 0 || !now[i].ws) continue;
        for (int k = 0; k < n; k++) {
            if (k == i || now[k].ws != now[i].ws || !strcmp(now[k].app_id, now[i].app_id) || win_by_id(now[k].id) < 0) continue;
            int used[WM_MAX_WIN];
            for (int u = 0; u < n; u++) used[u] = now[u].ws;
            int to = free_workspace(used, n);
            if (wm_move(&now[i], to) == 0) {
                now[i].ws = to;
                if (now[i].focused || ws == now[k].ws) wm_workspace_go(ws = to);
            }
            break;
        }
    }
    memcpy(V.win, now, sizeof now);
    V.nwin = n;
    V.ws = ws;
    V.front = -1;
    for (int i = 0; i < n; i++)
        if (V.win[i].ws == ws && (V.front < 0 || V.win[i].focused)) V.front = i;
    /* Last in front first; windows that went are forgotten. */
    unsigned long r[WM_MAX_WIN] = {0};
    int nr = 0;
    if (V.front >= 0) r[nr++] = V.win[V.front].id;
    for (int i = 0; i < V.nrecent; i++)
        if (win_by_id(V.recent[i]) >= 0 && !(nr && r[0] == V.recent[i])) r[nr++] = V.recent[i];
    for (int i = 0; i < n; i++) {
        int seen = 0;
        for (int k = 0; k < nr; k++) seen |= r[k] == V.win[i].id;
        if (!seen && nr < WM_MAX_WIN) r[nr++] = V.win[i].id;
    }
    memcpy(V.recent, r, sizeof r);
    V.nrecent = nr;
    if (V.front >= 0) V.start_app = -1;  /* it's here */
    const char *cap[WM_MAX_WIN];
    unsigned long ids[WM_MAX_WIN];
    for (int i = 0; i < n; i++) ids[i] = V.win[i].id, cap[i] = V.win[i].capture;
    thumbs_set_windows(ids, cap, n);
    if (V.mode == S_OPEN && !V.nrecent && V.lift_card < 0) V.pull.target = 0;
    count_open();
    redraw_all();
    start_anim();
    write_state();
}

static gboolean refresh_soon(gpointer d) { *(guint *)d = 0; refresh(); return G_SOURCE_REMOVE; }

static gboolean open_events(gpointer d);
static gboolean on_events(GIOChannel *ch, GIOCondition c, gpointer d)
{
    static guint soon;
    if ((c & (G_IO_HUP | G_IO_ERR)) || wm_event_read(V.ev_fd) < 0) {
        close(V.ev_fd);
        V.ev_fd = -1;
        g_timeout_add(1000, open_events, NULL);
        return G_SOURCE_REMOVE;
    }
    if (!soon) soon = g_timeout_add(40, refresh_soon, &soon);
    return G_SOURCE_CONTINUE;
}
static gboolean open_events(gpointer d)
{
    V.ev_fd = wm_event_fd();
    if (V.ev_fd < 0) return G_SOURCE_CONTINUE;
    GIOChannel *ch = g_io_channel_unix_new(V.ev_fd);
    g_io_add_watch(ch, G_IO_IN | G_IO_HUP | G_IO_ERR, on_events, NULL);
    g_io_channel_unref(ch);
    refresh();
    return G_SOURCE_REMOVE;
}

static int empty_workspace(void)
{
    int used[WM_MAX_WIN];
    for (int i = 0; i < V.nwin; i++) used[i] = V.win[i].ws;
    return free_workspace(used, V.nwin);
}

static void keyboard(int on)
{
    if (on == V.keyboard) return;
    V.keyboard = on;
    if (V.kbd_pid > 0) kill(V.kbd_pid, on ? SIGUSR2 : SIGUSR1);  /* show, hide */
    redraw(V.acell);
}

/* The keyboard as chosen in Settings > Keyboard (~/.config/nexa/phone-keyboard):
 * "size=s|m|l" and "layouts=greek,arabic,..." (added to the Latin one). */
static void read_kbd_prefs(char *size, char *layers, size_t n)
{
    static const char *const extra[] = {"cyrillic", "greek", "arabic", "persian", "hebrew", "georgian"};
    char *p = g_build_filename(g_get_user_config_dir(), "nexa", "phone-keyboard", NULL), *t = NULL;
    *size = 'm';
    g_strlcpy(layers, "simple,special,emoji", n);
    if (g_file_get_contents(p, &t, NULL, NULL)) {
        char **l = g_strsplit(t, "\n", 8);
        for (char **q = l; *q; q++) {
            if (g_str_has_prefix(*q, "size=") && (*q)[5] && strchr("sml", (*q)[5])) *size = (*q)[5];
            if (!g_str_has_prefix(*q, "layouts=")) continue;
            char **w = g_strsplit(*q + 8, ",", 12);
            for (size_t i = 0; i < G_N_ELEMENTS(extra); i++)
                if (g_strv_contains((const char *const *)w, extra[i])) {
                    g_strlcat(layers, ",", n);
                    g_strlcat(layers, extra[i], n);
                }
            g_strfreev(w);
        }
        g_strfreev(l);
        g_free(t);
    }
    g_free(p);
}

/* The on-screen keyboard (wvkbd) waits hidden; it goes when we go. */
static void kbd_setup(gpointer d) { prctl(PR_SET_PDEATHSIG, SIGTERM); }
static void kbd_gone(GPid pid, gint status, gpointer d);
static gboolean start_keyboard(gpointer d)
{
    char height[16], font[24];
    if (V.kbd_pid || V.kbd_starts++ > 5) return G_SOURCE_REMOVE;
    read_kbd_prefs(&V.kbd_size, V.kbd_layers, sizeof V.kbd_layers);
    snprintf(height, sizeof height, "%d", (int)((V.kbd_size == 's' ? 180 : V.kbd_size == 'l' ? 250 : 210) * V.U));
    snprintf(font, sizeof font, "Inter %d", (int)(10 * V.U));
    char *argv[] = {"wvkbd-mobintl", "--hidden", "-H", height, "-L", height, "-R", "9", "--fn", font, "--bg", "160f26f5", "--fg", "3a2d5a",
                    "--fg-sp", "281d42", "--press", "ee4579", "--press-sp", "ee4579", "--swipe", "ee4579", "--swipe-sp", "ee4579",
                    "--text", "ffffff", "--text-sp", "ffffff", "-l", V.kbd_layers, NULL};
    if (g_spawn_async(NULL, argv, NULL, G_SPAWN_SEARCH_PATH | G_SPAWN_DO_NOT_REAP_CHILD | G_SPAWN_STDOUT_TO_DEV_NULL | G_SPAWN_STDERR_TO_DEV_NULL,
                      kbd_setup, NULL, &V.kbd_pid, NULL))
        g_child_watch_add(V.kbd_pid, kbd_gone, NULL);
    write_state();
    return G_SOURCE_REMOVE;
}
static void kbd_gone(GPid pid, gint status, gpointer d)
{
    g_spawn_close_pid(pid);
    V.kbd_pid = 0;
    V.keyboard = 0;
    redraw(V.acell);
    g_timeout_add(2000, start_keyboard, NULL);
}

static void end_search(void)
{
    if (!V.searching) return;
    V.searching = 0;
    V.query[0] = 0;
    keyboard(0);
    apply_search();
    nexa_spring_init(&V.scroll, NEXA_SPRING_SMOOTH, 0);
}

static void begin_search(void)
{
    V.searching = 1;
    V.query[0] = 0;
    keyboard(1);
    apply_search();
    nexa_spring_init(&V.scroll, NEXA_SPRING_SMOOTH, 0);
    redraw(V.ahome);
    write_state();
}

static void go_home(void)
{
    V.pull.target = 0;
    keyboard(0);
    if (V.front < 0) {
        V.start_app = -1;
        V.scroll.target = 0;
    } else {
        wm_workspace_go(empty_workspace());
    }
    end_search();
    V.menu_app = -1;
    redraw_all();
    start_anim();
    write_state();
}

static void focus_window(int w)
{
    if (w < 0) return;
    V.start_app = -1;
    keyboard(0);
    wm_focus(&V.win[w]);
}

/* A tile was tapped: bring the app forward, or start it on a workspace of
 * its own, its colour filling the screen until it is there. */
static void open_app(int i, double x, double y)
{
    if (i < 0 || i >= V.napp) return;
    for (int r = 0; r < V.nrecent; r++) {
        int w = win_by_id(V.recent[r]);
        if (w >= 0 && app_of(V.win[w].app_id) == i) {
            end_search();
            focus_window(w);
            return;
        }
    }
    char id[128];
    snprintf(id, sizeof id, "%s", V.app[i].id);
    GdkAppLaunchContext *ctx = gdk_display_get_app_launch_context(gdk_display_get_default());
    GError *err = NULL;
    int ok = g_app_info_launch(G_APP_INFO(V.app[i].info), NULL, G_APP_LAUNCH_CONTEXT(ctx), &err);
    if (err) g_printerr("nexa-hive: %s: %s\n", id, err->message);
    g_clear_error(&err);
    g_object_unref(ctx);
    end_search();
    if (!ok) return;
    V.start_app = i;
    V.start_at = now_s();
    V.start_x = x;
    V.start_y = y;
    nexa_spring_init(&V.start_grow, NEXA_SPRING_SMOOTH, 0);
    V.start_grow.target = 1;
    if (!V.animations) nexa_spring_snap(&V.start_grow);
    start_anim();
    write_state();
}

static void open_by_id(const char *id)
{
    for (int i = 0; i < V.napp; i++)
        if (!strcmp(V.app[i].id, id)) {
            if (V.front >= 0) wm_workspace_go(empty_workspace());
            open_app(i, V.W / 2, V.H);
            return;
        }
    spawn((const char *[]){id, NULL});
}

/* ---------- home ---------- */

static void draw_tile_shape(cairo_t *cr, const struct app *a, double cx, double cy, double r)
{
    cairo_pattern_t *g = cairo_pattern_create_linear(cx - r * 0.5, cy - r, cx + r * 0.5, cy + r);
    cairo_pattern_add_color_stop_rgb(g, 0, a->top.r, a->top.g, a->top.b);
    cairo_pattern_add_color_stop_rgb(g, 1, a->bottom.r, a->bottom.g, a->bottom.b);
    hexagon(cr, cx, cy, r, r * 0.2);
    cairo_set_source(cr, g);
    cairo_fill(cr);
    cairo_pattern_destroy(g);
}

static void draw_glyph(cairo_t *cr, const struct app *a, double cx, double cy, double scale)
{
    if (!a->glyph) return;
    double sx = 1, sy = 1;
    cairo_surface_get_device_scale(a->glyph, &sx, &sy);
    double w = cairo_image_surface_get_width(a->glyph) / sx, h = cairo_image_surface_get_height(a->glyph) / sy;
    cairo_save(cr);
    cairo_translate(cr, cx, cy);
    cairo_scale(cr, scale, scale);
    cairo_set_source_surface(cr, a->glyph, -w / 2, -h / 2);
    cairo_paint(cr);
    cairo_restore(cr);
}

static void draw_tile(cairo_t *cr, const struct app *a, double cx, double cy)
{
    double r = V.grid.r * (1 - 0.07 * a->press), U = V.U;
    hexagon(cr, cx, cy + 2.5 * U, r, r * 0.2);
    ink(cr, INK, 0.24);
    cairo_fill(cr);
    draw_tile_shape(cr, a, cx, cy, r);
    draw_glyph(cr, a, cx, cy, r / V.grid.r);
    static const double size[] = {13.5, 12.5, 11};  /* large, medium, small icons */
    double w = V.grid.cell_w - 4 * U, y = cy + V.grid.r + 11 * U, dot = a->open ? 9 * U : 0;
    const char *font = "Inter Medium";
    double tw = text_box(cr, font, size[V.grid.across - 3] * U, a->name, 0, 0, 0, w - dot, 1, WHITE, 0);
    double x = cx - (tw + dot) / 2;
    if (a->open) {  /* open: a drop of light before its name */
        hexagon(cr, x + 3 * U, y, 3 * U, 0.6 * U);
        ink(cr, WHITE, 1);
        cairo_fill(cr);
    }
    text_box(cr, font, size[V.grid.across - 3] * U, a->name, x + dot, y, 0, w - dot, 1, WHITE, 1);
}

static double scroll_max(void)
{
    double bottom = V.grid_top + grid_height(&V.grid, V.nshown) + (CELL_H + 62) * V.U;
    return fmax(0, bottom - V.H);
}

static void menu_rects(GdkRectangle *a, GdkRectangle *b)
{
    double U = V.U;
    *a = (GdkRectangle){(int)(30 * U), (int)(V.H - (CELL_H + 118) * U), (int)(300 * U), (int)(46 * U)};
    *b = (GdkRectangle){a->x, (int)(V.H - (CELL_H + 64) * U), a->width, a->height};
}

/* The icon sizes offered when one is held: three hexagons, each as big as
 * it makes the tiles look beside the others. */
static void size_choice(int across, double *x, double *y, double *r)
{
    double U = V.U;
    *x = V.W - 122 * U + (across - 4) * -66 * U;
    *y = V.H - (CELL_H + 160) * U;
    *r = (across == 3 ? 27 : across == 4 ? 22 : 17) * U;
}

static void draw_start(cairo_t *cr)
{
    const struct app *a = &V.app[V.start_app];
    double k = clamp(V.start_grow.value, 0, 1), U = V.U, t = now_s() - V.start_at;
    double cx = V.start_x + (V.W / 2 - V.start_x) * k, cy = V.start_y + (V.H * 0.46 - V.start_y) * k;
    draw_tile_shape(cr, a, cx, cy, V.grid.r + (V.H * 1.35 - V.grid.r) * k * k);
    draw_glyph(cr, a, cx, cy, 1 + 0.5 * k);
    if (k < 0.8) return;
    double al = (k - 0.8) * 5, R = V.grid.r * 1.15;
    hexagon(cr, cx, cy, R, R * 0.2);
    cairo_set_line_width(cr, 3 * U);
    ink(cr, WHITE, 0.22 * al);
    cairo_stroke_preserve(cr);
    double per = 6 * R, dash[2] = {per * 0.2, per * 0.8};
    cairo_set_dash(cr, dash, 2, -t * per * 0.45);
    cairo_set_line_cap(cr, CAIRO_LINE_CAP_ROUND);
    ink(cr, WHITE, 0.95 * al);
    cairo_stroke(cr);
    cairo_set_dash(cr, NULL, 0, 0);
    text(cr, "Inter Display Bold", 24 * U, a->name, cx, cy + R + 40 * U, 1, WHITE, al);
    text(cr, "Inter", 13 * U, t > 12 ? "Still opening..." : "Opening...", cx, cy + R + 66 * U, 1, WHITE, 0.8 * al);
}

static gboolean draw_home(GtkWidget *w, cairo_t *cr, gpointer d)
{
    double U = V.U, sc = V.scroll.value;
    paint_sky(cr);
    if (V.front >= 0) return FALSE;  /* only the sky shows around an app */
    char buf[160];
    time_t now = time(NULL);
    struct tm tm;
    localtime_r(&now, &tm);
    if (!V.searching) {
        double fade = clamp(1 - sc / (120 * U), 0, 1), y = 88 * U - sc * 0.6;
        if (fade > 0) {
            char hh[4], mm[4];
            nexa_clock(&tm, hh, mm);
            double hw = text(cr, "Inter Display Black", 92 * U, hh, 18 * U, y, 0, WHITE, fade);
            text(cr, "Inter Display Thin", 92 * U, mm, 24 * U + hw, y, 0, WHITE, fade);
            strftime(buf, sizeof buf, "%A, %-d %B", &tm);
            text(cr, "Inter Semi-Bold", 16 * U, buf, 22 * U, y + 62 * U, 0, WHITE, fade);
            if (V.nrecent) snprintf(buf, sizeof buf, "%d app%s open", V.nrecent, V.nrecent == 1 ? "" : "s");
            else snprintf(buf, sizeof buf, "Nothing open");
            if (V.nnote) snprintf(buf + strlen(buf), sizeof buf - strlen(buf), "  \xc2\xb7  %d notification%s", V.nnote, V.nnote == 1 ? "" : "s");
            text(cr, "Inter", 13 * U, buf, 22 * U, y + 84 * U, 0, WHITE, 0.82 * fade);
        }
    }
    for (int k = 0; k < V.nshown; k++) {
        double x, y;
        grid_cell(&V.grid, k, &x, &y);
        y += V.grid_top - sc;
        if (y + V.grid.r < 0 || y - V.grid.r > V.H) continue;
        draw_tile(cr, &V.app[V.shown[k]], x, y);
    }
    if (V.searching) {
        if (!V.nshown) text(cr, "Inter Semi-Bold", 16 * U, "No app with that name", V.W / 2, V.grid_top + 60 * U, 1, WHITE, 0.95);
        pill(cr, 16 * U, 40 * U, V.W - 32 * U, 50 * U, 25 * U);
        ink(cr, WHITE, 0.97);
        cairo_fill(cr);
        double tw = text_box(cr, "Inter Semi-Bold", 17 * U, V.query[0] ? V.query : "Which app?", 38 * U, 65 * U, 0, V.W - 160 * U, 1, INK, V.query[0] ? 1 : 0.5);
        if (V.query[0]) {
            cairo_rectangle(cr, 40 * U + tw, 54 * U, 2 * U, 22 * U);
            ink(cr, CORAL2, 1);
            cairo_fill(cr);
        }
        pill(cr, V.W - 112 * U, 47 * U, 89 * U, 36 * U, 18 * U);
        ink(cr, CORAL2, 1);
        cairo_fill(cr);
        text(cr, "Inter Semi-Bold", 13 * U, "Ask Nexa", V.W - 67.5 * U, 65 * U, 1, WHITE, 1);
    } else if (V.menu_app < 0) {
        /* The grid fades out into the sky under the search pill. */
        double y = V.H - (CELL_H + 58) * U;
        cairo_save(cr);
        cairo_rectangle(cr, 0, y - 34 * U, V.W, V.H - y + 34 * U);
        cairo_clip(cr);
        cairo_push_group(cr);
        paint_sky(cr);
        cairo_pop_group_to_source(cr);
        cairo_pattern_t *f = cairo_pattern_create_linear(0, y - 34 * U, 0, y + 22 * U);
        cairo_pattern_add_color_stop_rgba(f, 0, 0, 0, 0, 0);
        cairo_pattern_add_color_stop_rgba(f, 1, 0, 0, 0, 0.94);
        cairo_mask(cr, f);
        cairo_pattern_destroy(f);
        cairo_restore(cr);
        pill(cr, 60 * U, y, V.W - 120 * U, 46 * U, 23 * U);
        ink(cr, WHITE, 0.96);
        cairo_fill(cr);
        cairo_arc(cr, 84 * U, y + 22 * U, 6 * U, 0, 2 * G_PI);
        cairo_move_to(cr, 88.5 * U, y + 26.5 * U);
        cairo_line_to(cr, 93 * U, y + 31 * U);
        cairo_set_line_width(cr, 2.2 * U);
        cairo_set_line_cap(cr, CAIRO_LINE_CAP_ROUND);
        ink(cr, INK, 0.8);
        cairo_stroke(cr);
        text(cr, "Inter Medium", 14 * U, "Find an app, or ask Nexa", 104 * U, y + 23 * U, 0, INK, 0.75);
    }
    if (V.menu_app >= 0) {
        const struct app *a = &V.app[V.menu_app];
        GdkRectangle m, n;
        menu_rects(&m, &n);
        /* The apps stay in sight above, to see a size being tried; the one
         * held stays lit, unless it is behind the choices. */
        ink(cr, INK, 0.5);
        cairo_paint(cr);
        double sx, sy, sr, x, y;
        size_choice(4, &sx, &sy, &sr);
        double top = sy - 98 * U;
        for (int k = 0; k < V.nshown; k++) {
            if (V.shown[k] != V.menu_app) continue;
            grid_cell(&V.grid, k, &x, &y);
            y += V.grid_top - sc;
            if (y + V.grid.r < top) draw_tile(cr, a, x, y);
        }
        pill(cr, 0, top, V.W, V.H - top + 40 * U, 28 * U);
        ink(cr, mix(INK, hex(0x3a1c66), 0.55), 1);
        cairo_fill(cr);
        text(cr, "Inter Display Bold", 20 * U, a->name, 30 * U, top + 32 * U, 0, WHITE, 1);
        text(cr, "Inter Medium", 14 * U, "Icon size", 30 * U, sy, 0, WHITE, 0.8);
        for (int n = 3; n <= 5; n++) {
            size_choice(n, &sx, &sy, &sr);
            hexagon(cr, sx, sy, sr, sr * 0.2);
            ink(cr, WHITE, n == V.grid.across ? 1 : 0.18);
            cairo_fill(cr);
            text(cr, "Inter Semi-Bold", 12 * U, n == 3 ? "L" : n == 4 ? "M" : "S", sx, sy, 1, n == V.grid.across ? INK : WHITE, 1);
        }
        pill(cr, m.x, m.y, m.width, m.height, m.height / 2.0);
        ink(cr, WHITE, 1);
        cairo_fill(cr);
        text(cr, "Inter Semi-Bold", 14 * U, a->first ? "Take off the top" : "Keep at the top", V.W / 2, m.y + m.height / 2.0, 1, INK, 1);
        pill(cr, n.x, n.y, n.width, n.height, n.height / 2.0);
        ink(cr, a->open ? CORAL2 : WHITE, a->open ? 1 : 0.16);
        cairo_fill(cr);
        text(cr, "Inter Semi-Bold", 14 * U, a->open ? "Close the app" : "Open", V.W / 2, n.y + n.height / 2.0, 1, WHITE, 1);
    }
    if (V.start_app >= 0) draw_start(cr);
    return FALSE;
}

/* ---------- the status line ---------- */

static void draw_battery(cairo_t *cr, double x, double y, double U)
{
    /* A hexagon that fills up. */
    double r = 7.5 * U;
    hexagon(cr, x, y, r, r * 0.2);
    ink(cr, WHITE, 0.35);
    cairo_fill(cr);
    cairo_save(cr);
    double h = 2 * r * V.bat.percent / 100;
    cairo_rectangle(cr, x - r, y + r - h, 2 * r, h);
    cairo_clip(cr);
    hexagon(cr, x, y, r, r * 0.2);
    ink(cr, V.bat.percent <= 15 && !V.bat.charging ? CORAL : WHITE, 1);
    cairo_fill(cr);
    cairo_restore(cr);
}

static void line_items(cairo_t *cr, double x, double y, double U)
{
    char b[32];
    if (V.have_bat) {
        draw_battery(cr, x - 8 * U, y, U);
        snprintf(b, sizeof b, "%s%d%%", V.bat.charging ? "+" : "", V.bat.percent);
        x -= 20 * U;
        x -= text(cr, "Inter Semi-Bold", 12 * U, b, x, y, 2, WHITE, 1) + 10 * U;
    }
    if (V.net_wifi) {
        for (int i = 0; i < 3; i++) {
            cairo_arc(cr, x - 9 * U, y + 5 * U, (3 + 4 * i) * U, -0.75 * G_PI, -0.25 * G_PI);
            cairo_set_line_width(cr, 2.2 * U);
            cairo_set_line_cap(cr, CAIRO_LINE_CAP_ROUND);
            ink(cr, WHITE, i < V.net_bars ? 1 : 0.35);
            cairo_stroke(cr);
        }
        x -= 28 * U;
    } else if (V.net_wired) {
        x -= text(cr, "Inter Semi-Bold", 12 * U, "Wired", x, y, 2, WHITE, 1) + 10 * U;
    } else {
        x -= text(cr, "Inter Semi-Bold", 12 * U, "Offline", x, y, 2, WHITE, 0.8) + 10 * U;
    }
    if (V.quiet) x -= text(cr, "Inter Semi-Bold", 12 * U, "Quiet", x, y, 2, WHITE, 0.85) + 10 * U;
    if (V.muted) text(cr, "Inter Semi-Bold", 12 * U, "Muted", x, y, 2, WHITE, 0.85);
}

static gboolean draw_line(GtkWidget *w, cairo_t *cr, gpointer d)
{
    double U = V.U, y = LINE_H * U / 2;
    char b[16];
    time_t t = time(NULL);
    struct tm tm;
    localtime_r(&t, &tm);
    /* Home and the sheet have a big clock already. */
    if (V.front >= 0 && V.pull.value < 0.05) {
        char hh[4], mm[4];
        nexa_clock(&tm, hh, mm);
        snprintf(b, sizeof b, "%s:%s", hh, mm);
        text(cr, "Inter Bold", 13 * U, b, 16 * U, y, 0, WHITE, 1);
    }
    line_items(cr, V.W - 14 * U, y, U);
    return FALSE;
}

/* ---------- the Cell ---------- */

static gboolean draw_cell(GtkWidget *w, cairo_t *cr, gpointer d)
{
    double U = V.U, h = CELL_H * U, cx = V.W / 2, up = clamp(V.cell_pull.value, 0, 1);
    double half = (30 + 8 * up) * U, top = h - (15 + 9 * up) * U, dx = V.on == CELL && V.drag_axis == 1 ? clamp(V.x - V.x0, -40 * U, 40 * U) : 0;
    /* The top half of a hexagon, rising out of the edge. */
    cairo_new_path(cr);
    cairo_move_to(cr, cx + dx - half, h + 1);
    cairo_line_to(cr, cx + dx - half * 0.72, top + 3 * U);
    cairo_curve_to(cr, cx + dx - half * 0.66, top, cx + dx - half * 0.66, top, cx + dx - half * 0.52, top);
    cairo_line_to(cr, cx + dx + half * 0.52, top);
    cairo_curve_to(cr, cx + dx + half * 0.66, top, cx + dx + half * 0.66, top, cx + dx + half * 0.72, top + 3 * U);
    cairo_line_to(cr, cx + dx + half, h + 1);
    cairo_close_path(cr);
    ink(cr, V.held ? CORAL : WHITE, 0.95);
    cairo_fill(cr);
    if (V.mode == S_CLOSED && (V.front >= 0 || V.searching)) {  /* the on-screen keyboard's key */
        double kx = V.W - 32 * U, ky = h / 2;
        pill(cr, kx - 13 * U, ky - 8 * U, 26 * U, 16 * U, 4 * U);
        ink(cr, WHITE, V.keyboard ? 1 : 0.75);
        cairo_set_line_width(cr, 1.6 * U);
        if (V.keyboard) cairo_fill(cr); else cairo_stroke(cr);
        for (int r = 0; r < 2; r++)
            for (int c = 0; c < 4; c++) cairo_rectangle(cr, kx - 8.6 * U + c * 5 * U, ky - 4.4 * U + r * 4 * U, 2 * U, 2 * U);
        cairo_rectangle(cr, kx - 5 * U, ky + 3.6 * U, 10 * U, 1.8 * U);
        ink(cr, V.keyboard ? INK : WHITE, 0.9);
        cairo_fill(cr);
    }
    return FALSE;
}

/* ---------- the sheet ---------- */

static const char *const TOGGLE[NTOGGLES] = {"Wi-Fi", "Bluetooth", "Quiet", "Mute", "Settings", "Lock", "Power"};

/* Four, and three nested under them. */
static void toggle_at(int i, double *x, double *y, double *r)
{
    double U = V.U, w = (V.W - 32 * U - 3 * 7 * U) / 4, pitch = w + 7 * U;
    *r = w / sqrt(3);
    *x = i < 4 ? 16 * U + w / 2 + i * pitch : 16 * U + w + 3.5 * U + (i - 4) * pitch;
    *y = 152 * U + *r + (i < 4 ? 0 : pitch * sqrt(3) / 2);
}

static double sliders_top(void)
{
    double x, y, r;
    toggle_at(6, &x, &y, &r);
    return y + r + 16 * V.U + (V.power_open ? 56 * V.U : 0);
}
static double notes_top(void) { return sliders_top() + (V.bright >= 0 ? 108 : 58) * V.U; }

static void draw_toggle_glyph(cairo_t *cr, int i, double x, double y, double s, rgb c)
{
    ink(cr, c, 1);
    cairo_set_line_width(cr, s * 0.13);
    cairo_set_line_cap(cr, CAIRO_LINE_CAP_ROUND);
    cairo_set_line_join(cr, CAIRO_LINE_JOIN_ROUND);
    switch (i) {
    case T_WIFI:
        for (int k = 0; k < 3; k++) {
            cairo_new_sub_path(cr);
            cairo_arc(cr, x, y + s * 0.38, s * (0.1 + 0.3 * k), -0.75 * G_PI, -0.25 * G_PI);
        }
        break;
    case T_BT:
        cairo_move_to(cr, x - s * 0.28, y - s * 0.25);
        cairo_line_to(cr, x + s * 0.28, y + s * 0.25);
        cairo_line_to(cr, x, y + s * 0.5);
        cairo_line_to(cr, x, y - s * 0.5);
        cairo_line_to(cr, x + s * 0.28, y - s * 0.25);
        cairo_line_to(cr, x - s * 0.28, y + s * 0.25);
        break;
    case T_QUIET:
        cairo_arc(cr, x, y, s * 0.44, 0, 2 * G_PI);
        cairo_move_to(cr, x - s * 0.2, y);
        cairo_line_to(cr, x + s * 0.2, y);
        break;
    case T_MUTE:
        cairo_move_to(cr, x - s * 0.45, y - s * 0.15);
        cairo_line_to(cr, x - s * 0.22, y - s * 0.15);
        cairo_line_to(cr, x + s * 0.02, y - s * 0.4);
        cairo_line_to(cr, x + s * 0.02, y + s * 0.4);
        cairo_line_to(cr, x - s * 0.22, y + s * 0.15);
        cairo_line_to(cr, x - s * 0.45, y + s * 0.15);
        cairo_close_path(cr);
        cairo_move_to(cr, x + s * 0.2, y - s * 0.15);
        cairo_line_to(cr, x + s * 0.48, y + s * 0.15);
        cairo_move_to(cr, x + s * 0.48, y - s * 0.15);
        cairo_line_to(cr, x + s * 0.2, y + s * 0.15);
        break;
    case T_SETTINGS:
        for (int k = 0; k < 3; k++) {
            double yy = y + (k - 1) * s * 0.34, kx = x + (k == 1 ? 0.2 : -0.18) * s;
            cairo_move_to(cr, x - s * 0.45, yy);
            cairo_line_to(cr, x + s * 0.45, yy);
            cairo_new_sub_path(cr);
            cairo_arc(cr, kx, yy, s * 0.07, 0, 2 * G_PI);
        }
        break;
    case T_LOCK:
        pill(cr, x - s * 0.34, y - s * 0.05, s * 0.68, s * 0.5, s * 0.1);
        cairo_new_sub_path(cr);
        cairo_arc(cr, x, y - s * 0.1, s * 0.22, G_PI, 0);
        break;
    default:
        cairo_new_sub_path(cr);
        cairo_arc(cr, x, y + s * 0.04, s * 0.38, -0.3 * G_PI, 1.3 * G_PI);
        cairo_move_to(cr, x, y - s * 0.48);
        cairo_line_to(cr, x, y - s * 0.05);
    }
    cairo_stroke(cr);
}

static void draw_slider(cairo_t *cr, double y, const char *name, int percent)
{
    double U = V.U, x = 16 * U, w = V.W - 32 * U, h = 42 * U, f = clamp(percent / 100.0, 0, 1);
    char b[16];
    pill(cr, x, y, w, h, h / 2);
    ink(cr, WHITE, 0.16);
    cairo_fill_preserve(cr);
    cairo_save(cr);
    cairo_clip(cr);
    cairo_rectangle(cr, x, y, w * f, h);
    ink(cr, WHITE, 0.95);
    cairo_fill(cr);
    /* The words change colour where the light has reached them. */
    snprintf(b, sizeof b, "%d%%", percent);
    if (name[0] == 'N') b[0] = 0;
    for (int k = 0; k < 2; k++) {
        cairo_save(cr);
        if (k) cairo_rectangle(cr, x, y, w * f, h); else cairo_rectangle(cr, x + w * f, y, w, h);
        cairo_clip(cr);
        text(cr, "Inter Semi-Bold", 14 * U, name, x + 20 * U, y + h / 2, 0, k ? INK : WHITE, 1);
        text(cr, "Inter Semi-Bold", 14 * U, b, x + w - 20 * U, y + h / 2, 2, k ? INK : WHITE, 0.9);
        cairo_restore(cr);
    }
    cairo_restore(cr);
}

static double note_height(const struct note *n) { return (n->body[0] ? 74 : 56) * V.U; }

static void draw_sheet_quick(cairo_t *cr)
{
    double U = V.U;
    char b[64];
    time_t t = time(NULL);
    struct tm tm;
    localtime_r(&t, &tm);
    char hh[4], mm[4];
    nexa_clock(&tm, hh, mm);
    double hw = text(cr, "Inter Display Black", 58 * U, hh, 18 * U, 78 * U, 0, WHITE, 1);
    text(cr, "Inter Display Thin", 58 * U, mm, 22 * U + hw, 78 * U, 0, WHITE, 1);
    strftime(b, sizeof b, "%A, %-d %B", &tm);
    text(cr, "Inter Medium", 14 * U, b, 20 * U, 120 * U, 0, WHITE, 0.9);
    for (int i = 0; i < NTOGGLES; i++) {
        double x, y, r;
        toggle_at(i, &x, &y, &r);
        int on = V.lit[i] || (i == T_POWER && V.power_open), dead = !V.have[i];
        hexagon(cr, x, y, r, r * 0.2);
        if (on) {
            cairo_pattern_t *g = cairo_pattern_create_linear(x - r, y - r, x + r, y + r);
            cairo_pattern_add_color_stop_rgb(g, 0, CORAL.r, CORAL.g, CORAL.b);
            cairo_pattern_add_color_stop_rgb(g, 1, CORAL2.r, CORAL2.g, CORAL2.b);
            cairo_set_source(cr, g);
            cairo_fill(cr);
            cairo_pattern_destroy(g);
        } else {
            ink(cr, WHITE, dead ? 0.07 : 0.16);
            cairo_fill(cr);
        }
        rgb c = dead ? mix(INK, WHITE, 0.55) : WHITE;
        draw_toggle_glyph(cr, i, x, y - r * 0.16, r * 0.62, c);
        text(cr, "Inter Semi-Bold", 10.5 * U, TOGGLE[i], x, y + r * 0.42, 1, c, 1);
    }
    double y = sliders_top();
    if (V.power_open) {
        static const char *const what[2] = {"Restart", "Turn off"};
        for (int k = 0; k < 2; k++) {
            double w = (V.W - 40 * U) / 2;
            pill(cr, 16 * U + k * (w + 8 * U), y - 56 * U, w, 42 * U, 21 * U);
            ink(cr, k ? CORAL2 : WHITE, k ? 1 : 0.95);
            cairo_fill(cr);
            text(cr, "Inter Semi-Bold", 14 * U, what[k], 16 * U + k * (w + 8 * U) + w / 2, y - 35 * U, 1, k ? WHITE : INK, 1);
        }
    }
    draw_slider(cr, y, !V.have[T_MUTE] ? "No sound output" : V.muted ? "Volume (muted)" : "Volume", V.volume);
    if (V.bright >= 0) draw_slider(cr, y + 50 * U, "Brightness", V.bright);
    y = notes_top();
    text(cr, "Inter Bold", 15 * U, V.nnote ? "Notifications" : "No notifications", 20 * U, y + 10 * U, 0, WHITE, V.nnote ? 1 : 0.7);
    if (V.nnote) text(cr, "Inter Semi-Bold", 13 * U, "Clear", V.W - 24 * U, y + 10 * U, 2, WHITE, 0.9);
    y += 30 * U;
    cairo_save(cr);
    cairo_rectangle(cr, 0, y - 4 * U, V.W, V.H - CELL_H * U - y);
    cairo_clip(cr);
    y -= V.sheet_scroll;
    for (int k = 0; k < V.nnote; k++) {
        const struct note *n = &V.note[k];
        double h = note_height(n), dx = V.down_note == k ? V.note_dx : 0;
        if (y + h > 0 && y < V.H) {
            pill(cr, 16 * U + dx, y, V.W - 32 * U, h, 18 * U);
            ink(cr, WHITE, 0.94);
            cairo_fill(cr);
            text_box(cr, "Inter Semi-Bold", 11 * U, n->app[0] ? n->app : "NexaOS", 32 * U + dx, y + 15 * U, 0, V.W - 64 * U, 1, CORAL2, 1);
            text_box(cr, "Inter Semi-Bold", 14 * U, n->summary, 32 * U + dx, y + 34 * U, 0, V.W - 64 * U, 1, INK, 1);
            if (n->body[0]) {
                char one[330];
                snprintf(one, sizeof one, "%s", n->body);
                for (char *c = one; *c; c++) if (*c == '\n') *c = ' ';
                text_box(cr, "Inter", 12 * U, one, 32 * U + dx, y + 54 * U, 0, V.W - 64 * U, 1, INK, 0.75);
            }
        }
        y += h + 8 * U;
    }
    cairo_restore(cr);
}

/* ---------- open apps ---------- */

static double card_w(void) { return V.W * 0.68; }
static double card_h(void) { return V.H * 0.62; }

static void draw_sheet_open(cairo_t *cr)
{
    double U = V.U, cw = card_w(), ch = card_h(), top = V.H * 0.15;
    if (!V.nrecent) {
        text(cr, "Inter Display Bold", 22 * U, "Nothing open", V.W / 2, V.H * 0.45, 1, WHITE, 0.95);
        return;
    }
    for (int k = V.nrecent - 1; k >= 0; k--) {
        int w = win_by_id(V.recent[k]);
        if (w < 0) continue;
        double off = k - V.cards.value, s = 1 - 0.1 * fmin(1, fabs(off));
        double cx = V.W / 2 + off * (cw + 14 * U), cy = top + ch / 2 + 24 * U - (V.lift_card == k ? V.lift.value : 0);
        if (cx + cw < 0 || cx - cw > V.W) continue;
        int i = app_of(V.win[w].app_id);
        cairo_save(cr);
        cairo_translate(cr, cx, cy);
        cairo_scale(cr, s, s);
        /* Two corners cut like a hexagon's. */
        double c = 34 * U, r = 14 * U, x0 = -cw / 2, y0 = -ch / 2, x1 = cw / 2, y1 = ch / 2;
        cairo_new_path(cr);
        cairo_move_to(cr, x0 + r, y0);
        cairo_line_to(cr, x1 - c, y0);
        cairo_line_to(cr, x1, y0 + c * 0.58);
        cairo_line_to(cr, x1, y1 - r);
        cairo_arc(cr, x1 - r, y1 - r, r, 0, G_PI / 2);
        cairo_line_to(cr, x0 + c, y1);
        cairo_line_to(cr, x0, y1 - c * 0.58);
        cairo_line_to(cr, x0, y0 + r);
        cairo_arc(cr, x0 + r, y0 + r, r, G_PI, 1.5 * G_PI);
        cairo_close_path(cr);
        cairo_surface_t *pic = thumbs_get(V.win[w].id);
        if (i >= 0) {
            cairo_pattern_t *g = cairo_pattern_create_linear(x0, y0, x1, y1);
            cairo_pattern_add_color_stop_rgb(g, 0, V.app[i].top.r, V.app[i].top.g, V.app[i].top.b);
            cairo_pattern_add_color_stop_rgb(g, 1, V.app[i].bottom.r, V.app[i].bottom.g, V.app[i].bottom.b);
            cairo_set_source(cr, g);
            cairo_pattern_destroy(g);
        } else ink(cr, mix(INK, WHITE, 0.25), 1);
        cairo_fill_preserve(cr);
        if (pic) {
            double pw = cairo_image_surface_get_width(pic), ph = cairo_image_surface_get_height(pic), f = fmax(cw / pw, ch / ph);
            cairo_save(cr);
            cairo_clip(cr);
            cairo_translate(cr, -pw * f / 2, y0);
            cairo_scale(cr, f, f);
            cairo_set_source_surface(cr, pic, 0, 0);
            cairo_paint(cr);
            cairo_restore(cr);
        } else {
            cairo_new_path(cr);
            if (i >= 0) draw_glyph(cr, &V.app[i], 0, 0, 1.4);
        }
        /* Its tile and name on the card's top edge. */
        if (i >= 0) {
            draw_tile_shape(cr, &V.app[i], x0 + 26 * U, y0 - 6 * U, 25 * U);
            draw_glyph(cr, &V.app[i], x0 + 26 * U, y0 - 6 * U, 25 * U / V.grid.r);
        }
        text_box(cr, "Inter Semi-Bold", 15 * U, i >= 0 ? V.app[i].name : V.win[w].title, x0 + 58 * U, y0 - 17 * U, 0, cw - 66 * U, 1, WHITE, 1);
        cairo_restore(cr);
    }
    double y = V.H - (CELL_H + 66) * U;
    pill(cr, V.W / 2 - 70 * U, y, 140 * U, 42 * U, 21 * U);
    ink(cr, WHITE, 0.18);
    cairo_fill(cr);
    text(cr, "Inter Semi-Bold", 14 * U, "Close all", V.W / 2, y + 21 * U, 1, WHITE, 1);
}

static gboolean draw_sheet(GtkWidget *w, cairo_t *cr, gpointer d)
{
    double p = clamp(V.pull.value, 0, 1);
    if (V.mode == S_CLOSED || p <= 0) return FALSE;
    cairo_save(cr);
    if (V.mode == S_PULL) {
        /* It comes down with the finger, its lower edge a shallow point. */
        double y = V.H * p, tip = 34 * V.U * (1 - p);
        cairo_move_to(cr, 0, 0);
        cairo_line_to(cr, V.W, 0);
        cairo_line_to(cr, V.W, y);
        cairo_line_to(cr, V.W / 2, y + tip);
        cairo_line_to(cr, 0, y);
        cairo_close_path(cr);
        cairo_clip(cr);
        paint_sky(cr);
        ink(cr, INK, 0.45);
        cairo_paint(cr);
        cairo_translate(cr, 0, -(1 - p) * 60 * V.U);
        draw_sheet_quick(cr);
    } else {
        cairo_push_group(cr);
        paint_sky(cr);
        ink(cr, INK, 0.38);
        cairo_paint(cr);
        cairo_translate(cr, 0, (1 - p) * 90 * V.U);
        draw_sheet_open(cr);
        cairo_pop_group_to_source(cr);
        cairo_paint_with_alpha(cr, p);
    }
    cairo_restore(cr);
    return FALSE;
}

/* ---------- quick settings: reading and changing ---------- */

typedef void (*out_cb)(const char *out);
static void cmd_done(GObject *src, GAsyncResult *res, gpointer cb)
{
    char *out = NULL;
    if (g_subprocess_communicate_utf8_finish(G_SUBPROCESS(src), res, &out, NULL, NULL) && cb) ((out_cb)cb)(out ? out : "");
    g_free(out);
    g_object_unref(src);
}
static void run(const char *const *argv, out_cb cb)
{
    GSubprocess *p = g_subprocess_newv(argv, G_SUBPROCESS_FLAGS_STDOUT_PIPE | G_SUBPROCESS_FLAGS_STDERR_SILENCE, NULL);
    if (p) g_subprocess_communicate_utf8_async(p, NULL, NULL, cmd_done, (gpointer)cb);
}

static void got_volume(const char *out)
{
    int pc, m;
    if (parse_volume(out, &pc, &m) == 0) {
        if (!V.slider) V.volume = pc;
        V.muted = V.lit[T_MUTE] = m;
    }
    V.have[T_MUTE] = 1;
    redraw(V.asheet);
    redraw(V.aline);
    write_state();
}
static void read_volume(void) { run((const char *[]){"wpctl", "get-volume", "@DEFAULT_AUDIO_SINK@", NULL}, got_volume); }
static void got_quiet(const char *out)
{
    V.quiet = V.lit[T_QUIET] = strstr(out, "do-not-disturb") != NULL;
    redraw(V.asheet);
    redraw(V.aline);
    write_state();
}
static void drop_gone(void)
{
    int n = 0;
    for (int k = 0; k < V.nnote; k++) {
        int g = 0;
        for (int i = 0; i < V.ngone && i < MAX_NOTES; i++) g |= V.gone[i] == V.note[k].id;
        if (!g) V.note[n++] = V.note[k];
    }
    V.nnote = n;
}
static void got_list(const char *out)
{
    V.nnote = parse_mako(out, V.cleared, V.note, 0, MAX_NOTES);
    drop_gone();
    redraw(V.asheet);
    redraw(V.ahome);
    write_state();
}
static void got_history(const char *out)
{
    V.nnote = parse_mako(out, V.cleared, V.note, V.nnote, MAX_NOTES);
    drop_gone();
    redraw(V.asheet);
    redraw(V.ahome);
    write_state();
}
static void got_list_first(const char *out)
{
    got_list(out);
    run((const char *[]){"nexa-signalctl", "history", NULL}, got_history);
}

static char *cleared_path(void) { return g_build_filename(g_get_user_cache_dir(), "nexa", "notifications-cleared", NULL); }
static void read_notes(void)
{
    char *p = cleared_path(), *t = NULL;
    if (g_file_get_contents(p, &t, NULL, NULL)) V.cleared = atoi(t);
    g_free(t);
    g_free(p);
    run((const char *[]){"nexa-signalctl", "list", NULL}, got_list_first);
}
static void clear_notes(void)
{
    for (int k = 0; k < V.nnote; k++) if (V.note[k].id > V.cleared) V.cleared = V.note[k].id;
    char *p = cleared_path(), *dir = g_path_get_dirname(p), num[24];
    g_mkdir_with_parents(dir, 0700);
    snprintf(num, sizeof num, "%d", V.cleared);
    g_file_set_contents(p, num, -1, NULL);
    g_free(dir);
    g_free(p);
    V.nnote = 0;
    spawn((const char *[]){"nexa-signalctl", "dismiss", "--all", NULL});
    redraw_all();
    write_state();
}

/* Powered of the first adapter that has `iface` (iwd's Device, BlueZ's
 * Adapter1). The bus name and interface come in `d`: 0 Wi-Fi, 1 Bluetooth. */
static const char *const BUS[2] = {"net.connman.iwd", "org.bluez"}, *const IFACE[2] = {"net.connman.iwd.Device", "org.bluez.Adapter1"};
static void got_objects(GObject *src, GAsyncResult *res, gpointer d)
{
    int k = GPOINTER_TO_INT(d), t = k ? T_BT : T_WIFI;
    char *path = k ? V.bt_path : V.wifi_path;
    GVariant *r = g_dbus_connection_call_finish(G_DBUS_CONNECTION(src), res, NULL);
    V.have[t] = V.lit[t] = 0;
    if (r) {
        GVariantIter *objs;
        const char *p;
        GVariant *ifs;
        g_variant_get(r, "(a{oa{sa{sv}}})", &objs);
        while (g_variant_iter_next(objs, "{&o@a{sa{sv}}}", &p, &ifs)) {
            GVariant *dev = g_variant_lookup_value(ifs, IFACE[k], G_VARIANT_TYPE("a{sv}"));
            gboolean on = FALSE;
            if (dev && !V.have[t] && g_variant_lookup(dev, "Powered", "b", &on)) {
                V.have[t] = 1;
                V.lit[t] = on;
                g_strlcpy(path, p, 200);
            }
            if (dev) g_variant_unref(dev);
            g_variant_unref(ifs);
        }
        g_variant_iter_free(objs);
        g_variant_unref(r);
    }
    redraw(V.asheet);
    write_state();
}
static void read_radio(int k)
{
    if (V.sys) g_dbus_connection_call(V.sys, BUS[k], "/", "org.freedesktop.DBus.ObjectManager", "GetManagedObjects", NULL,
                                      G_VARIANT_TYPE("(a{oa{sa{sv}}})"), G_DBUS_CALL_FLAGS_NO_AUTO_START, 3000, NULL, got_objects, GINT_TO_POINTER(k));
}
static void set_radio_done(GObject *src, GAsyncResult *res, gpointer d)
{
    GVariant *r = g_dbus_connection_call_finish(G_DBUS_CONNECTION(src), res, NULL);
    if (r) g_variant_unref(r);
    read_radio(GPOINTER_TO_INT(d));
}
static void set_radio(int k, int on)
{
    g_dbus_connection_call(V.sys, BUS[k], k ? V.bt_path : V.wifi_path, "org.freedesktop.DBus.Properties", "Set",
                           g_variant_new("(ssv)", IFACE[k], "Powered", g_variant_new_boolean(on)), NULL, 0, 5000, NULL, set_radio_done, GINT_TO_POINTER(k));
}

static gboolean send_slider(gpointer d)
{
    char v[32];
    V.slider_id = 0;
    if (GPOINTER_TO_INT(d) == 1) {
        snprintf(v, sizeof v, "%d%%", V.volume);
        run((const char *[]){"wpctl", "set-volume", "@DEFAULT_AUDIO_SINK@", v, NULL}, NULL);
    } else {
        snprintf(v, sizeof v, "{\"percent\": %d}", V.bright < 1 ? 1 : V.bright);
        run((const char *[]){"nexa-brokerd", "call", "set_brightness", v, NULL}, NULL);
    }
    return G_SOURCE_REMOVE;
}
static void slide_to(double x)
{
    int p = (int)round(clamp((x - 16 * V.U) / (V.W - 32 * V.U), 0, 1) * 100);
    if (V.slider == 1) V.volume = p; else V.bright = p < 1 ? 1 : p;
    if (!V.slider_id) V.slider_id = g_timeout_add(80, send_slider, GINT_TO_POINTER(V.slider));
    redraw(V.asheet);
}

static void toggle(int i)
{
    if (!V.have[i]) return;
    switch (i) {
    case T_WIFI: case T_BT:
        V.lit[i] = !V.lit[i];
        set_radio(i == T_BT, V.lit[i]);
        break;
    case T_QUIET:
        V.quiet = V.lit[i] = !V.lit[i];
        run((const char *[]){"nexa-signalctl", "mode", V.lit[i] ? "-a" : "-r", "do-not-disturb", NULL}, NULL);
        break;
    case T_MUTE:
        V.muted = V.lit[i] = !V.lit[i];
        run((const char *[]){"wpctl", "set-mute", "@DEFAULT_AUDIO_SINK@", V.lit[i] ? "1" : "0", NULL}, NULL);
        break;
    case T_SETTINGS:
        V.pull.target = 0;
        open_by_id("nexa-settings");
        break;
    case T_LOCK:
        V.pull.target = 0;
        spawn((const char *[]){"nexa-lock", NULL});
        break;
    case T_POWER:
        V.power_open = !V.power_open;
        break;
    }
    redraw_all();
    start_anim();
    write_state();
}

static void show_sheet(int mode)
{
    if (V.mode != mode) {
        V.mode = mode;
        nexa_spring_init(&V.pull, NEXA_SPRING_SNAPPY, 0);
        V.power_open = 0;
        V.sheet_scroll = 0;
        V.lift_card = -1;
        gtk_widget_show_all(V.sheet);
        if (mode == S_PULL) {
            V.have[T_QUIET] = V.have[T_SETTINGS] = V.have[T_LOCK] = V.have[T_POWER] = 1;
            read_volume();
            read_notes();
            read_radio(0);
            read_radio(1);
            run((const char *[]){"nexa-signalctl", "mode", NULL}, got_quiet);
            V.bright = backlight_read("/sys/class/backlight");
        } else {
            /* The app in front is the first card; from home, the last used. */
            nexa_spring_init(&V.cards, NEXA_SPRING_SNAPPY, 0);
            keyboard(0);
            thumbs_run(1, V.nrecent ? V.recent[0] : 0);
        }
    }
    start_anim();
}

/* ---------- motion ---------- */

static gboolean anim(gpointer d)
{
    double t = now_s(), dt = t - V.anim_at;
    int busy = 0;
    V.anim_at = t;
    if (V.fling && V.on != HOME) {
        V.scroll.value = V.scroll.target = clamp(V.scroll.value + V.fling * dt, 0, scroll_max());
        V.fling *= exp(-dt * 4.5);
        if (fabs(V.fling) < 20 || V.scroll.value <= 0 || V.scroll.value >= scroll_max()) V.fling = 0;
        busy = 1;
        redraw(V.ahome);
    } else if (V.on != HOME) {
        V.scroll.target = clamp(V.scroll.target, 0, scroll_max());
        if (nexa_spring_step(&V.scroll, dt)) busy = 1, redraw(V.ahome);
    }
    for (int i = 0; i < V.napp; i++) {
        double to = V.on == HOME && V.down_app == i && !V.moved, p = V.app[i].press;
        if (p == to) continue;
        V.app[i].press = fabs(p - to) < 0.03 ? to : p + (to - p) * fmin(1, dt * 18);
        busy = 1;
        redraw(V.ahome);
    }
    if (V.start_app >= 0) {
        if (t - V.start_at > SPLASH_S) V.start_app = -1;
        else nexa_spring_step(&V.start_grow, dt);
        busy = 1;
        redraw(V.ahome);
    }
    if (V.on != CELL) V.cell_pull.target = 0;
    if (nexa_spring_step(&V.cell_pull, dt)) busy = 1, redraw(V.acell);
    if (V.mode != S_CLOSED) {
        int pulling = V.on == LINE || (V.on == SHEET && V.drag_axis == 3);
        if (!pulling && nexa_spring_step(&V.pull, dt)) busy = 1, redraw(V.asheet), redraw(V.aline);
        if (V.on != SHEET && nexa_spring_step(&V.cards, dt)) busy = 1, redraw(V.asheet);
        if (V.lift_card >= 0 && V.on != SHEET) {
            if (nexa_spring_step(&V.lift, dt)) busy = 1, redraw(V.asheet);
            else V.lift_card = -1, refresh();
        }
        if (!pulling && V.pull.value <= 0 && V.pull.target <= 0) {
            V.mode = S_CLOSED;
            thumbs_run(0, 0);
            gtk_widget_hide(V.sheet);
            redraw(V.aline);
            write_state();
        }
    }
    static double placed;
    if (nexa_spring_step(&V.banner_y, dt)) busy = 1;
    if (V.banner_y.value != placed) {
        placed = V.banner_y.value;
        redraw(V.abanner);
    }
    if (V.banner_y.value <= 0 && V.banner_y.target <= 0 && gtk_widget_get_visible(V.banner)) {
        gtk_widget_hide(V.banner);
    }
    if (!V.animations) {
        nexa_spring_snap(&V.pull);
        nexa_spring_snap(&V.scroll);
        nexa_spring_snap(&V.cards);
        nexa_spring_snap(&V.cell_pull);
    }
    if (busy) return G_SOURCE_CONTINUE;
    V.anim_id = 0;
    write_state();
    return G_SOURCE_REMOVE;
}
static void start_anim(void)
{
    if (V.anim_id) return;
    V.anim_at = now_s();
    V.anim_id = g_timeout_add(16, anim, NULL);
}

/* ---------- the finger ---------- */

static int tile_under(double x, double y)
{
    int k = grid_hit(&V.grid, V.nshown, x, y - V.grid_top + V.scroll.value);
    return k < 0 ? -1 : V.shown[k];
}

static gboolean on_hold(gpointer d)
{
    V.hold_id = 0;
    if (V.moved) return G_SOURCE_REMOVE;
    if (V.on == CELL) {
        V.held = 1;
        redraw(V.acell);
        open_by_id("nexa-ai");
    } else if (V.on == HOME && V.down_app >= 0 && V.menu_app < 0) {
        V.held = 1;
        V.menu_app = V.down_app;
        redraw(V.ahome);
    }
    write_state();
    return G_SOURCE_REMOVE;
}

static int note_under(double y)
{
    double at = notes_top() + 30 * V.U - V.sheet_scroll;
    for (int k = 0; k < V.nnote; k++) {
        double h = note_height(&V.note[k]);
        if (y >= at && y < at + h) return k;
        at += h + 8 * V.U;
    }
    return -1;
}

static void finger_down(int on, double x, double y)
{
    V.on = on;
    V.moved = V.held = V.drag_axis = 0;
    V.x0 = V.x = x;
    V.y0 = V.y = y;
    V.vx = V.vy = 0;
    V.t_last = V.t_down = now_s();
    V.down_app = V.down_card = V.down_note = -1;
    V.slider = 0;
    V.fling = 0;
    if (on == HOME) {
        V.scroll.target = V.scroll.value;
        V.pull_from = V.scroll.value;
        V.scroll.velocity = 0;
        if (V.menu_app < 0 && V.front < 0 && V.start_app < 0) V.down_app = tile_under(x, y);
        double pill_y = V.H - (CELL_H + 58) * V.U;
        if (!V.searching && y >= pill_y && y < pill_y + 46 * V.U && x > 60 * V.U && x < V.W - 60 * V.U) V.down_app = -1;
    } else if (on == SHEET) {
        V.pull_from = V.mode == S_OPEN ? V.cards.value : V.sheet_scroll;
        if (V.mode == S_OPEN) {
            double off = (x - V.W / 2) / (card_w() + 14 * V.U);
            int k = (int)lround(V.cards.value + off);
            if (k >= 0 && k < V.nrecent && y > V.H * 0.12 && y < V.H * 0.15 + card_h() + 30 * V.U) V.down_card = k;
        } else {
            double s = sliders_top();
            if (y >= s && y < s + 42 * V.U) V.slider = 1;
            else if (V.bright >= 0 && y >= s + 50 * V.U && y < s + 92 * V.U) V.slider = 2;
            else V.down_note = note_under(y);
            if (V.slider) slide_to(x);
        }
    }
    if (V.hold_id) g_source_remove(V.hold_id);
    V.hold_id = g_timeout_add(HOLD_MS, on_hold, NULL);
    start_anim();
}

static void finger_move(double x, double y)
{
    if (!V.on) return;
    double t = now_s(), dt = fmax(t - V.t_last, 0.004), U = V.U;
    V.vx = 0.6 * V.vx + 0.4 * (x - V.x) / dt;
    V.vy = 0.6 * V.vy + 0.4 * (y - V.y) / dt;
    V.t_last = t;
    V.x = x;
    V.y = y;
    double dx = x - V.x0, dy = y - V.y0;
    if (!V.moved && hypot(dx, dy) > SLOP * U) {
        V.moved = 1;
        V.drag_axis = fabs(dx) > fabs(dy) ? 1 : 2;
        if (V.on == HOME && V.drag_axis == 2 && dy > 0 && V.pull_from <= 0 && !V.searching) {
            V.on = LINE;  /* home at the top, pulled further: the sheet */
            show_sheet(S_PULL);
        }
    }
    if (V.slider) {
        slide_to(x);
        return;
    }
    if (!V.moved || V.held) return;
    switch (V.on) {
    case HOME:
        if (V.drag_axis == 2 && V.menu_app < 0) {
            double m = scroll_max(), v = V.pull_from - dy;
            if (v < 0) v *= 0.3;
            if (v > m) v = m + (v - m) * 0.3;
            V.scroll.value = V.scroll.target = v;
            redraw(V.ahome);
        }
        break;
    case LINE:
        if (V.mode != S_PULL) show_sheet(S_PULL);
        V.pull.value = V.pull.target = clamp(dy / (V.H * 0.55), 0, 1);
        redraw(V.asheet);
        redraw(V.aline);
        break;
    case CELL:
        if (V.drag_axis == 2) {
            V.cell_pull.value = V.cell_pull.target = clamp(-dy / (50 * U), 0, 1);
            if (-dy > 46 * U && V.mode != S_OPEN) show_sheet(S_OPEN), V.pull.target = 1;
        }
        redraw(V.acell);
        break;
    case SHEET:
        if (V.mode == S_OPEN) {
            if (V.drag_axis == 1) V.cards.value = V.cards.target = clamp(V.pull_from - dx / (card_w() + 14 * U), -0.3, V.nrecent - 0.7);
            else if (V.down_card >= 0) {
                V.lift_card = V.down_card;
                V.lift.value = V.lift.target = fmax(0, -dy);
            }
        } else if (V.drag_axis == 1 && V.down_note >= 0) V.note_dx = dx;
        else if (V.drag_axis != 1) {
            /* Up: the sheet goes away, unless there are notes below to see. */
            double total = 0, room = V.H - CELL_H * U - notes_top() - 30 * U;
            for (int k = 0; k < V.nnote; k++) total += note_height(&V.note[k]) + 8 * U;
            double most = fmax(0, total - room);
            if (V.down_note >= 0 && most > 0 && V.drag_axis == 2) V.sheet_scroll = clamp(V.pull_from - dy, 0, most);
            else {
                V.drag_axis = 3;
                V.pull.value = V.pull.target = clamp(1 + dy / (V.H * 0.55), 0, 1);
                redraw(V.aline);
            }
        }
        redraw(V.asheet);
        break;
    case BANNER:
        break;
    }
}

static int in(const GdkRectangle *r, double x, double y) { return x >= r->x && x < r->x + r->width && y >= r->y && y < r->y + r->height; }

static void send_signal(const char *cmd, unsigned id, const char *rest)
{
    char line[128];
    if (!V.conn) return;
    int n = snprintf(line, sizeof line, "{\"cmd\": \"%s\", \"id\": %u%s}\n", cmd, id, rest);
    g_output_stream_write_all(g_io_stream_get_output_stream(G_IO_STREAM(V.conn)), line, (gsize)n, NULL, NULL, NULL);
}

static void lay_grid(void)
{
    grid_init(&V.grid, V.W, V.across, V.U);
}

static void set_size(int across)
{
    char id[128] = "", n[8];
    if (V.menu_app >= 0) memcpy(id, V.app[V.menu_app].id, sizeof id);
    V.across = across;
    snprintf(n, sizeof n, "%d\n", across);
    char *dir = g_path_get_dirname(V.size_path);
    g_mkdir_with_parents(dir, 0700);
    g_file_set_contents(V.size_path, n, -1, NULL);
    g_free(dir);
    lay_grid();
    load_apps();  /* its glyphs at the new size */
    for (int i = 0; i < V.napp; i++) if (!strcmp(V.app[i].id, id)) V.menu_app = i;
    V.scroll.target = clamp(V.scroll.target, 0, scroll_max());
    start_anim();
    redraw(V.ahome);
    write_state();
}

static void home_tap(double x, double y)
{
    double U = V.U;
    if (V.front >= 0) return;
    if (V.menu_app >= 0) {
        GdkRectangle a, b;
        menu_rects(&a, &b);
        struct app *p = &V.app[V.menu_app];
        for (int n = 3; n <= 5; n++) {
            double sx, sy, sr;
            size_choice(n, &sx, &sy, &sr);
            if (fabs(x - sx) < 33 * U && fabs(y - sy) < 30 * U) {
                set_size(n);  /* and stay, to try another */
                return;
            }
        }
        if (in(&a, x, y)) {
            if (p->first) {
                int n = 0;
                for (int i = 0; i < V.nfirst; i++)
                    if (strcmp(V.first[i], p->id)) memmove(V.first[n++], V.first[i], 128);
                V.nfirst = n;
            } else if (V.nfirst < MAX_APPS) memcpy(V.first[V.nfirst++], p->id, 128);
            save_first();
            load_apps();
        } else if (in(&b, x, y)) {
            if (p->open) {
                for (int w = 0; w < V.nwin; w++)
                    if (app_of(V.win[w].app_id) == V.menu_app) wm_close(&V.win[w]);
            } else open_app(V.menu_app, V.W / 2, V.H / 2);
        }
        V.menu_app = -1;
        redraw(V.ahome);
        return;
    }
    if (V.start_app >= 0) return;
    if (V.searching) {
        if (y >= 40 * U && y < 90 * U) {
            if (x > V.W - 120 * U) open_by_id("nexa-ai"); else keyboard(!V.keyboard);
            return;
        }
    } else {
        double py = V.H - (CELL_H + 58) * U;
        if (y >= py && y < py + 46 * U && x > 60 * U && x < V.W - 60 * U) {
            begin_search();
            return;
        }
    }
    if (V.down_app >= 0) {
        for (int k = 0; k < V.nshown; k++)
            if (V.shown[k] == V.down_app) {
                double cx, cy;
                grid_cell(&V.grid, k, &cx, &cy);
                open_app(V.down_app, cx, cy + V.grid_top - V.scroll.value);
                return;
            }
    }
}

static void sheet_tap(double x, double y)
{
    double U = V.U;
    if (V.mode == S_OPEN) {
        double by = V.H - (CELL_H + 66) * U;
        if (V.nrecent && y >= by && y < by + 42 * U && fabs(x - V.W / 2) < 70 * U) {
            for (int w = 0; w < V.nwin; w++) wm_close(&V.win[w]);
            V.pull.target = 0;
        } else if (V.down_card >= 0) {
            focus_window(win_by_id(V.recent[V.down_card]));
            V.pull.target = 0;
        } else V.pull.target = 0;
        return;
    }
    for (int i = 0; i < NTOGGLES; i++) {
        double tx, ty, r;
        toggle_at(i, &tx, &ty, &r);
        if (hex_inside(x - tx, y - ty, r)) {
            toggle(i);
            return;
        }
    }
    if (V.power_open) {
        double py = sliders_top() - 56 * U;
        if (y >= py && y < py + 42 * U) {
            spawn((const char *[]){"nexa-brokerd", "call", x < V.W / 2 ? "reboot" : "poweroff", NULL});
            return;
        }
    }
    double ny = notes_top();
    if (V.nnote && y > ny - 8 * U && y < ny + 28 * U && x > V.W - 90 * U) clear_notes();
    else if (V.down_note >= 0 && V.down_note < V.nnote) {
        send_signal("invoke", (unsigned)V.note[V.down_note].id, ", \"action\": \"default\"");
        V.pull.target = 0;
    }
}

static void finger_up(double x, double y)
{
    int on = V.on;
    double U = V.U, dx = x - V.x0, dy = y - V.y0;
    if (V.hold_id) g_source_remove(V.hold_id);
    V.hold_id = 0;
    if (now_s() - V.t_last > 0.12) V.vx = V.vy = 0;  /* it rested before it lifted */
    V.on = NONE_;
    if (V.held) {
        V.held = 0;
        V.down_app = -1;
        redraw_all();
        start_anim();
        return;
    }
    if (V.slider) {
        V.slider = 0;
    } else switch (on) {
    case HOME:
        if (!V.moved) home_tap(x, y);
        else if (V.drag_axis == 2) {
            if (V.scroll.value < 0 || V.scroll.value > scroll_max()) V.scroll.target = clamp(V.scroll.value, 0, scroll_max());
            else V.fling = -V.vy;
        }
        break;
    case LINE:
        if (V.mode != S_PULL && !V.moved) show_sheet(S_PULL), V.pull.target = 1;
        else {
            V.pull.velocity = V.vy / (V.H * 0.55);
            V.pull.target = V.vy > 300 * U / 2 || (V.pull.value > 0.35 && V.vy > -300 * U / 2);
        }
        break;
    case CELL:
        if (!V.moved) {
            double kx = V.W - 32 * U;
            if (V.mode == S_CLOSED && (V.front >= 0 || V.searching) && x > kx - 28 * U) keyboard(!V.keyboard);
            else go_home();
        } else if (V.drag_axis == 1 && fabs(dx) > 36 * U && V.nrecent > 1 && V.mode == S_CLOSED) {
            /* In the order they were opened, so going back and forth is steady. */
            int at = -1, order[WM_MAX_WIN], n = 0;
            for (int w = 0; w < V.nwin; w++) {
                int k = n++;
                while (k > 0 && V.win[order[k - 1]].id > V.win[w].id) order[k] = order[k - 1], k--;
                order[k] = w;
            }
            for (int k = 0; k < n; k++) if (order[k] == V.front) at = k;
            if (at < 0) focus_window(win_by_id(V.recent[0]));
            else focus_window(order[(at + (dx < 0 ? 1 : n - 1)) % n]);
        } else if (V.drag_axis == 1 && V.front < 0 && V.nrecent && fabs(dx) > 36 * U) focus_window(win_by_id(V.recent[0]));
        break;
    case SHEET:
        if (!V.moved) sheet_tap(x, y);
        else if (V.mode == S_OPEN) {
            if (V.drag_axis == 1) V.cards.target = clamp(round(V.cards.value - V.vx / (card_w() * 4)), 0, fmax(0, V.nrecent - 1));
            else if (V.lift_card >= 0) {
                if (-dy > 90 * U || (V.vy < -500 * U / 2 && -dy > 20 * U)) {
                    int w = win_by_id(V.recent[V.lift_card]);
                    if (w >= 0) wm_close(&V.win[w]);
                    V.lift.target = V.H;
                    if (V.cards.target > V.nrecent - 2) V.cards.target = fmax(0, V.nrecent - 2);
                } else V.lift.target = 0;
            } else if (dy > 80 * U) V.pull.target = 0;
        } else if (V.drag_axis == 1 && V.down_note >= 0 && V.down_note < V.nnote && fabs(V.note_dx) > V.W * 0.3) {
            char id[16];
            snprintf(id, sizeof id, "%d", V.note[V.down_note].id);
            spawn((const char *[]){"nexa-signalctl", "dismiss", id, NULL});
            V.gone[V.ngone++ % MAX_NOTES] = V.note[V.down_note].id;
            drop_gone();
        } else if (V.drag_axis == 3) {
            V.pull.velocity = V.vy / (V.H * 0.55);
            V.pull.target = !(V.vy < -300 * U / 2 || V.pull.value < 0.7);
        }
        break;
    case BANNER:
        if (!V.moved) {
            send_signal(V.sig.def ? "invoke" : "dismiss", V.sig.id, V.sig.def ? ", \"action\": \"default\"" : "");
            for (int i = 0; !V.sig.def && i < V.napp; i++)
                if (V.sig.desktop[0] && !strcmp(V.app[i].id, V.sig.desktop)) { open_by_id(V.app[i].id); break; }
        } else send_signal("dismiss", V.sig.id, "");
        V.banner_y.target = 0;
        break;
    }
    V.note_dx = 0;
    V.down_app = V.down_note = -1;
    redraw_all();
    start_anim();
    write_state();
}

static gboolean on_button(GtkWidget *w, GdkEventButton *e, gpointer d)
{
    if (e->button != 1 || (e->type != GDK_BUTTON_PRESS && e->type != GDK_BUTTON_RELEASE)) return TRUE;
    if (e->type == GDK_BUTTON_PRESS) finger_down(GPOINTER_TO_INT(d), e->x, e->y);
    else if (V.on) finger_up(e->x, e->y);
    return TRUE;
}
static gboolean on_motion(GtkWidget *w, GdkEventMotion *e, gpointer d)
{
    finger_move(e->x, e->y);
    return TRUE;
}
static gboolean on_wheel(GtkWidget *w, GdkEventScroll *e, gpointer d)
{
    double dy = e->direction == GDK_SCROLL_UP ? -1 : e->direction == GDK_SCROLL_DOWN ? 1 : 0;
    if (e->direction == GDK_SCROLL_SMOOTH) dy = e->delta_y;
    if (V.front < 0) V.scroll.target = clamp(V.scroll.target + dy * 90 * V.U, 0, scroll_max());
    start_anim();
    return TRUE;
}

static gboolean on_key(GtkWidget *w, GdkEventKey *e, gpointer d)
{
    if (!V.searching) {  /* a real keyboard: typing on home searches */
        if (V.front >= 0 || V.menu_app >= 0 || e->keyval == ' ' || !g_unichar_isgraph(gdk_keyval_to_unicode(e->keyval)) ||
            (e->state & (GDK_CONTROL_MASK | GDK_MOD1_MASK))) return FALSE;
        begin_search();
        keyboard(0);
    }
    size_t n = strlen(V.query);
    if (e->keyval == GDK_KEY_Escape) go_home();
    else if (e->keyval == GDK_KEY_BackSpace) {
        if (n) *g_utf8_find_prev_char(V.query, V.query + n) = 0;
    } else if (e->keyval == GDK_KEY_Return || e->keyval == GDK_KEY_KP_Enter) {
        if (V.nshown && V.query[0]) open_app(V.shown[0], V.W / 2, V.grid_top + V.grid.r);
        return TRUE;
    } else {
        gunichar c = gdk_keyval_to_unicode(e->keyval);
        char u[7] = "";
        if (!c || !g_unichar_isprint(c) || (e->state & (GDK_CONTROL_MASK | GDK_MOD1_MASK))) return FALSE;
        u[g_unichar_to_utf8(c, u)] = 0;
        if (n + strlen(u) < sizeof V.query) strcat(V.query, u);
    }
    apply_search();
    redraw(V.ahome);
    write_state();
    return TRUE;
}

/* ---------- notifications ---------- */

static gboolean draw_banner(GtkWidget *w, cairo_t *cr, gpointer d)
{
    double U = V.U, h = 66 * U;
    int i = -1;
    /* It slides inside its surface: one moved off the screen would get no
     * frames to come back with. */
    cairo_translate(cr, 0, (fmin(V.banner_y.value, 1.05) - 1) * 80 * U);
    for (int k = 0; k < V.napp; k++) if (!strcmp(V.app[k].id, V.sig.desktop)) i = k;
    pill(cr, 12 * U, 4 * U, V.W - 24 * U, h, 22 * U);
    ink(cr, mix(INK, hex(0x5b2fa0), 0.25), 0.98);
    cairo_fill_preserve(cr);
    cairo_set_line_width(cr, 1.2 * U);
    ink(cr, WHITE, 0.22);
    cairo_stroke(cr);
    if (i >= 0) {
        draw_tile_shape(cr, &V.app[i], 44 * U, 4 * U + h / 2, 23 * U);
        draw_glyph(cr, &V.app[i], 44 * U, 4 * U + h / 2, 23 * U / V.grid.r);
    } else {
        hexagon(cr, 44 * U, 4 * U + h / 2, 23 * U, 5 * U);
        ink(cr, CORAL2, 1);
        cairo_fill(cr);
        char c[8] = "N";
        if (V.sig.app[0]) g_strlcpy(c, V.sig.app, (gsize)(g_utf8_next_char(V.sig.app) - V.sig.app) + 1);
        text(cr, "Inter Bold", 18 * U, c, 44 * U, 4 * U + h / 2, 1, WHITE, 1);
    }
    double tw = V.W - 100 * U;
    text_box(cr, "Inter Semi-Bold", 14 * U, V.sig.summary, 76 * U, (V.sig.body[0] ? 27 : 37) * U, 0, tw, 1, WHITE, 1);
    if (V.sig.body[0]) text_box(cr, "Inter", 12.5 * U, V.sig.body, 76 * U, 47 * U, 0, tw, 1, WHITE, 0.82);
    return FALSE;
}

static void one_line(char *out, size_t cap, const char *s)
{
    snprintf(out, cap, "%s", s);
    utf8_cut(out);
    for (char *c = out; *c; c++) if (*c == '\n') *c = ' ';
}

static void apply_signals(char *line)
{
    struct jdoc d = {0};
    if (json_parse(&d, line) == 0 && !strcmp(json_str(&d, 0, "event", ""), "state")) {
        V.quiet = V.lit[T_QUIET] = (int)json_num(&d, 0, "quiet", 0);
        int arr = json_get(&d, 0, "signals"), first = arr >= 0 ? d.n[arr].child : -1;
        if (first >= 0) {
            unsigned id = (unsigned)json_num(&d, first, "id", 0);
            V.sig.id = id;
            one_line(V.sig.app, sizeof V.sig.app, json_str(&d, first, "app", ""));
            one_line(V.sig.desktop, sizeof V.sig.desktop, json_str(&d, first, "desktop", ""));
            if (g_str_has_suffix(V.sig.desktop, ".desktop")) V.sig.desktop[strlen(V.sig.desktop) - 8] = 0;
            one_line(V.sig.summary, sizeof V.sig.summary, json_str(&d, first, "summary", ""));
            one_line(V.sig.body, sizeof V.sig.body, json_str(&d, first, "body", ""));
            V.sig.def = 0;
            int acts = json_get(&d, first, "actions");
            for (int a = acts >= 0 ? d.n[acts].child : -1; a >= 0; a = d.n[a].next) {
                int k = d.n[a].child;
                if (k >= 0 && d.n[k].type == J_STR && !strcmp(d.n[k].str, "default")) V.sig.def = 1;
            }
            if (V.mode != S_PULL) {
                gtk_widget_show_all(V.banner);
                V.banner_y.target = 1;
                if (!V.animations) nexa_spring_snap(&V.banner_y);
            }
        } else V.banner_y.target = 0;
        read_notes();
        redraw(V.abanner);
        start_anim();
        write_state();
    }
    json_free(&d);
}

static gboolean connect_signals(gpointer d);
static void signals_line(GObject *src, GAsyncResult *res, gpointer d)
{
    gsize n;
    char *l = g_data_input_stream_read_line_finish(V.in, res, &n, NULL);
    if (!l) {
        g_clear_object(&V.in);
        g_clear_object(&V.conn);
        V.banner_y.target = 0;
        start_anim();
        g_timeout_add(2000, connect_signals, NULL);
        return;
    }
    if (n < (1u << 20)) apply_signals(l);
    g_free(l);
    g_data_input_stream_read_line_async(V.in, G_PRIORITY_DEFAULT, NULL, signals_line, NULL);
}
static gboolean connect_signals(gpointer d)
{
    const char *p = g_getenv("NEXA_SIGNALS_SOCKET");
    char *path = p && *p ? g_strdup(p) : g_build_filename(g_get_user_runtime_dir(), "nexa-signals.sock", NULL);
    GSocketClient *c = g_socket_client_new();
    GSocketAddress *a = g_unix_socket_address_new(path);
    V.conn = g_socket_client_connect(c, G_SOCKET_CONNECTABLE(a), NULL, NULL);
    g_object_unref(a);
    g_object_unref(c);
    g_free(path);
    if (!V.conn) return G_SOURCE_CONTINUE;
    static const char sub[] = "{\"cmd\": \"subscribe\"}\n";
    g_output_stream_write_all(g_io_stream_get_output_stream(G_IO_STREAM(V.conn)), sub, sizeof sub - 1, NULL, NULL, NULL);
    V.in = g_data_input_stream_new(g_io_stream_get_input_stream(G_IO_STREAM(V.conn)));
    g_data_input_stream_read_line_async(V.in, G_PRIORITY_DEFAULT, NULL, signals_line, NULL);
    return G_SOURCE_REMOVE;
}

/* ---------- status ---------- */

static void read_status(void)
{
    V.have_bat = battery_read("/sys/class/power_supply", &V.bat) == 0;
    V.net_wifi = V.net_wired = V.net_bars = 0;
    DIR *dir = opendir("/sys/class/net");
    for (struct dirent *e; dir && (e = readdir(dir));) {
        if (e->d_name[0] == '.' || !strcmp(e->d_name, "lo")) continue;
        char p[400], s[16] = "";
        snprintf(p, sizeof p, "/sys/class/net/%s/device", e->d_name);
        if (access(p, F_OK)) continue;  /* bridges, tunnels */
        snprintf(p, sizeof p, "/sys/class/net/%s/operstate", e->d_name);
        FILE *f = fopen(p, "r");
        if (f && !fgets(s, sizeof s, f)) s[0] = 0;
        if (f) fclose(f);
        if (strncmp(s, "up", 2)) continue;
        snprintf(p, sizeof p, "/sys/class/net/%s/wireless", e->d_name);
        if (access(p, F_OK) == 0) V.net_wifi = 1; else V.net_wired = 1;
    }
    if (dir) closedir(dir);
    FILE *f = V.net_wifi ? fopen("/proc/net/wireless", "r") : NULL;
    char l[256];
    while (f && fgets(l, sizeof l, f)) {
        double q;
        if (sscanf(l, " %*[^:]: %*s %lf", &q) == 1) V.net_bars = q > 50 ? 3 : q > 30 ? 2 : 1;
    }
    if (f) fclose(f);
}

/* ---------- choices made in Settings (~/.config/nexa) ---------- */

static gboolean read_prefs(gpointer d)
{
    char *sz = NULL, (*was)[128] = g_memdup2(V.first, sizeof V.first);
    int nwas = V.nfirst, across = V.across;
    *(guint *)d = 0;
    if (g_file_get_contents(V.size_path, &sz, NULL, NULL) && sz[0] >= '3' && sz[0] <= '5') across = sz[0] - '0';
    g_free(sz);
    load_first();
    int same = across == V.across && nwas == V.nfirst;
    for (int i = 0; same && i < nwas; i++) same = !strcmp(was[i], V.first[i]);
    if (!same) {
        V.across = across;
        lay_grid();
        load_apps();
        V.scroll.target = clamp(V.scroll.target, 0, scroll_max());
        start_anim();
    }
    g_free(was);
    /* Settings > Accessibility: GTK reads its own copy only at the start. */
    char *ap = g_build_filename(g_get_user_config_dir(), "nexa", "accessibility.json", NULL), *at = NULL;
    if (g_file_get_contents(ap, &at, NULL, NULL)) V.animations = !strstr(at, "\"reduce_motion\": true");
    g_free(ap);
    g_free(at);
    char size, layers[sizeof V.kbd_layers];
    read_kbd_prefs(&size, layers, sizeof layers);
    if (V.kbd_pid > 0 && (size != V.kbd_size || strcmp(layers, V.kbd_layers))) {
        V.kbd_starts = 0;
        kill(V.kbd_pid, SIGTERM);  /* kbd_gone starts it again, as chosen */
    }
    redraw_all();  /* the sky, the clock */
    write_state();
    return G_SOURCE_REMOVE;
}
static void on_prefs(GFileMonitor *m, GFile *f, GFile *o, GFileMonitorEvent e, gpointer d)
{
    static guint soon;
    if (!soon) soon = g_timeout_add(150, read_prefs, &soon);
}
static void watch_prefs(void)
{
    char *p = g_build_filename(g_get_user_config_dir(), "nexa", NULL);
    g_mkdir_with_parents(p, 0700);
    GFile *f = g_file_new_for_path(p);
    GFileMonitor *m = g_file_monitor_directory(f, G_FILE_MONITOR_NONE, NULL, NULL);  /* kept for good */
    if (m) g_signal_connect(m, "changed", G_CALLBACK(on_prefs), NULL);
    g_object_unref(f);
    g_free(p);
}

/* On the minute: the clock, the sky, the battery. */
static gboolean minute(gpointer d)
{
    read_status();
    redraw_all();
    g_timeout_add(1000 * (guint)(60 - time(NULL) % 60) + 50, minute, NULL);
    return G_SOURCE_REMOVE;
}
static gboolean every_10s(gpointer d)
{
    int a = V.net_wifi * 10 + V.net_wired * 100 + V.net_bars, b = V.have_bat ? V.bat.percent * 2 + V.bat.charging : -1;
    read_status();
    if (a != V.net_wifi * 10 + V.net_wired * 100 + V.net_bars || b != (V.have_bat ? V.bat.percent * 2 + V.bat.charging : -1)) redraw(V.aline);
    return G_SOURCE_CONTINUE;
}

static void write_state(void)
{
    const char *path = g_getenv("NEXA_HIVE_STATE");
    if (!path || !V.W) return;
    GString *s = g_string_new(NULL);
    time_t now = time(NULL);
    struct tm tm;
    char hh[4], mm[4];
    localtime_r(&now, &tm);
    nexa_clock(&tm, hh, mm);
    g_string_append_printf(s, "{\"screen\": [%.0f, %.0f], \"across\": %d, \"sky\": %d, \"kbd\": \"%c %s\", \"kbd_pid\": %d, \"clock\": \"%s:%s\", \"animations\": %d, \"glyph_px\": %d, \"home\": %d, \"front\": \"%s\", \"ws\": %d, \"windows\": %d, \"sheet\": \"%s\", \"pull\": %.2f, "
                           "\"searching\": %d, \"query\": \"%s\", \"starting\": \"%s\", \"menu\": \"%s\", \"scroll\": %.0f, \"scroll_max\": %.0f, "
                           "\"keyboard\": %d, \"notes\": %d, \"banner\": \"%s\", \"volume\": %d, \"muted\": %d, \"quiet\": %d, \"card\": %.1f, \"tiles\": [",
                           V.W, V.H, V.grid.across, sky_now(), V.kbd_size ? V.kbd_size : '-', V.kbd_layers, (int)V.kbd_pid, hh, mm, V.animations, glyph_px() * dense(), V.front < 0, V.front >= 0 ? V.win[V.front].app_id : "", V.ws, V.nwin,
                           V.mode == S_PULL ? "quick" : V.mode == S_OPEN ? "open" : "", V.pull.value, V.searching, strpbrk(V.query, "\"\\") ? "?" : V.query,
                           V.start_app >= 0 ? V.app[V.start_app].id : "", V.menu_app >= 0 ? V.app[V.menu_app].id : "", V.scroll.value, scroll_max(),
                           V.keyboard, V.nnote, V.banner_y.target > 0 ? "shown" : "", V.volume, V.muted, V.quiet, V.cards.target);
    for (int k = 0; k < V.nshown; k++) {
        double x, y;
        grid_cell(&V.grid, k, &x, &y);
        g_string_append_printf(s, "%s[\"%s\", %.0f, %.0f, %d]", k ? ", " : "", V.app[V.shown[k]].id, x, y + V.grid_top - V.scroll.value, V.app[V.shown[k]].open);
    }
    g_string_append(s, "], \"toggles\": [");
    for (int i = 0; i < NTOGGLES; i++) {
        double x, y, r;
        toggle_at(i, &x, &y, &r);
        g_string_append_printf(s, "%s[\"%s\", %.0f, %.0f, %d]", i ? ", " : "", TOGGLE[i], x, y, V.lit[i]);
    }
    g_string_append_printf(s, "], \"sliders\": %.0f, \"notes_y\": %.0f}\n", sliders_top(), notes_top());
    char *tmp = g_strconcat(path, ".tmp", NULL);
    if (g_file_set_contents(tmp, s->str, (gssize)s->len, NULL) && rename(tmp, path)) g_printerr("nexa-hive: can't write %s\n", path);
    g_free(tmp);
    g_string_free(s, TRUE);
}

/* ---------- surfaces ---------- */

static void on_size(GtkWidget *w, GdkRectangle *a, gpointer d)
{
    /* GTK first gives a window 200x200, before the screen's own size. */
    if (a->width < 300 || a->height < 400 || (a->width == V.W && a->height == V.H)) return;
    V.W = a->width;
    V.H = a->height;
    V.U = V.W / 360;
    lay_grid();
    V.grid_top = 188 * V.U;
    gtk_widget_set_size_request(V.aline, -1, (int)(LINE_H * V.U));
    gtk_widget_set_size_request(V.acell, -1, (int)(CELL_H * V.U));
    gtk_widget_set_size_request(V.abanner, -1, (int)(76 * V.U));
    gtk_layer_set_exclusive_zone(GTK_WINDOW(V.line), (int)(LINE_H * V.U));
    gtk_layer_set_exclusive_zone(GTK_WINDOW(V.cell), (int)(CELL_H * V.U));
    gtk_widget_show_all(V.line);
    gtk_widget_show_all(V.cell);
    load_apps();
    start_keyboard(NULL);
    write_state();
}

static void on_scale(GObject *o, GParamSpec *p, gpointer d) { if (V.W) load_apps(); }

static GtkWidget *surface(const char *name, GtkLayerShellLayer layer, int top, int bottom, int zone, int which, gboolean (*draw)(GtkWidget *, cairo_t *, gpointer), GtkWidget **area)
{
    GtkWidget *w = gtk_window_new(GTK_WINDOW_TOPLEVEL);
    GdkVisual *v = gdk_screen_get_rgba_visual(gtk_widget_get_screen(w));
    if (v) gtk_widget_set_visual(w, v);
    gtk_widget_set_app_paintable(w, TRUE);
    gtk_layer_init_for_window(GTK_WINDOW(w));
    gtk_layer_set_namespace(GTK_WINDOW(w), name);
    gtk_layer_set_layer(GTK_WINDOW(w), layer);
    gtk_layer_set_anchor(GTK_WINDOW(w), GTK_LAYER_SHELL_EDGE_LEFT, TRUE);
    gtk_layer_set_anchor(GTK_WINDOW(w), GTK_LAYER_SHELL_EDGE_RIGHT, TRUE);
    gtk_layer_set_anchor(GTK_WINDOW(w), GTK_LAYER_SHELL_EDGE_TOP, top);
    gtk_layer_set_anchor(GTK_WINDOW(w), GTK_LAYER_SHELL_EDGE_BOTTOM, bottom);
    gtk_layer_set_exclusive_zone(GTK_WINDOW(w), zone);
    GtkWidget *a = *area = gtk_drawing_area_new();
    gtk_widget_add_events(a, GDK_BUTTON_PRESS_MASK | GDK_BUTTON_RELEASE_MASK | GDK_BUTTON1_MOTION_MASK | GDK_SCROLL_MASK | GDK_SMOOTH_SCROLL_MASK);
    g_signal_connect(a, "draw", G_CALLBACK(draw), NULL);
    g_signal_connect(a, "button-press-event", G_CALLBACK(on_button), GINT_TO_POINTER(which));
    g_signal_connect(a, "button-release-event", G_CALLBACK(on_button), GINT_TO_POINTER(which));
    g_signal_connect(a, "motion-notify-event", G_CALLBACK(on_motion), NULL);
    gtk_container_add(GTK_CONTAINER(w), a);
    return w;
}

static void on_thumb(unsigned long id, int first) { if (V.mode == S_OPEN) redraw(V.asheet); }

static void on_system_bus(GObject *src, GAsyncResult *res, gpointer d) { V.sys = g_bus_get_finish(res, NULL); }

int main(int argc, char **argv)
{
    if (argc > 1) {
        fprintf(stderr, "usage: nexa-hive   (the phone's home; one per session)\n");
        return 2;
    }
    gtk_init(NULL, NULL);
    if (!gtk_layer_is_supported()) {
        fprintf(stderr, "nexa-hive: this session has no layer-shell (needs Sway)\n");
        return 1;
    }
    signal(SIGPIPE, SIG_IGN);
    snprintf(V.conf_path, sizeof V.conf_path, "%s/nexa/phone-home", g_get_user_config_dir());
    snprintf(V.size_path, sizeof V.size_path, "%s/nexa/phone-tiles", g_get_user_config_dir());
    gboolean on = TRUE;
    g_object_get(gtk_settings_get_default(), "gtk-enable-animations", &on, NULL);
    V.animations = on;
    /* The colours and glyphs come from the plain NexaHexa icons. */
    g_object_set(gtk_settings_get_default(), "gtk-icon-theme-name", "NexaHexa", NULL);
    nexa_spring_init(&V.scroll, NEXA_SPRING_SMOOTH, 0);
    nexa_spring_init(&V.pull, NEXA_SPRING_SNAPPY, 0);
    nexa_spring_init(&V.cards, NEXA_SPRING_SNAPPY, 0);
    nexa_spring_init(&V.lift, NEXA_SPRING_SMOOTH, 0);
    nexa_spring_init(&V.cell_pull, NEXA_SPRING_SNAPPY, 0);
    nexa_spring_init(&V.banner_y, NEXA_SPRING_SNAPPY, 0);
    char *sz = NULL;
    V.across = 4;
    if (g_file_get_contents(V.size_path, &sz, NULL, NULL) && sz[0] >= '3' && sz[0] <= '5') V.across = sz[0] - '0';
    g_free(sz);
    load_first();
    V.home = surface("nexa-hive-home", GTK_LAYER_SHELL_LAYER_BOTTOM, TRUE, TRUE, -1, HOME, draw_home, &V.ahome);
    /* A tap on home gives it the keyboard (for the search). Sway knows
     * "exclusive" only on the layers above the windows. */
    gtk_layer_set_keyboard_mode(GTK_WINDOW(V.home), GTK_LAYER_SHELL_KEYBOARD_MODE_ON_DEMAND);
    V.sheet = surface("nexa-hive-sheet", GTK_LAYER_SHELL_LAYER_TOP, TRUE, TRUE, -1, SHEET, draw_sheet, &V.asheet);
    V.line = surface("nexa-hive-line", GTK_LAYER_SHELL_LAYER_OVERLAY, TRUE, FALSE, 0, LINE, draw_line, &V.aline);
    V.cell = surface("nexa-hive-cell", GTK_LAYER_SHELL_LAYER_OVERLAY, FALSE, TRUE, 0, CELL, draw_cell, &V.acell);
    V.banner = surface("nexa-hive-banner", GTK_LAYER_SHELL_LAYER_OVERLAY, TRUE, FALSE, -1, BANNER, draw_banner, &V.abanner);
    g_signal_connect(V.ahome, "size-allocate", G_CALLBACK(on_size), NULL);
    g_signal_connect(V.ahome, "scroll-event", G_CALLBACK(on_wheel), NULL);
    g_signal_connect(V.home, "key-press-event", G_CALLBACK(on_key), NULL);
    g_signal_connect(V.ahome, "notify::scale-factor", G_CALLBACK(on_scale), NULL);
    thumbs_scale = 1.2;  /* the cards are big, and a phone's screen is dense */
    thumbs_on_change(on_thumb);
    read_status();
    g_signal_connect(g_app_info_monitor_get(), "changed", G_CALLBACK(on_apps_changed), NULL);
    gtk_widget_show_all(V.home);
    g_bus_get(G_BUS_TYPE_SYSTEM, NULL, on_system_bus, NULL);
    if (open_events(NULL)) g_timeout_add(1000, open_events, NULL);
    if (connect_signals(NULL)) g_timeout_add(1000, connect_signals, NULL);
    read_volume();
    watch_prefs();
    minute(NULL);
    g_timeout_add_seconds(10, every_10s, NULL);
    gtk_main();
    return 0;
}
