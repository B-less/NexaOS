/* phone_ui.h: a GTK 3 program in C (apps/) or NexaLang on a phone (Nexa
 * Mobile): what common/nexa_common/phone.py does for the apps in Python. A
 * large title with a way back instead of a title bar with window buttons,
 * the same stylesheet, lists that follow the finger, and the swipe in from
 * the screen's edge.
 *
 *     if (nexa_phone()) nexa_phone_window(win, go_back);   before it is shown
 *     nexa_phone_page(win, "Inbox", TRUE);                 a page with a way back
 *     nexa_phone_scroll(scroller);                         slide it with the finger
 *
 * What is put right in a scroller mustn't have a background of its own and a
 * margin or round corners: GTK then draws black there (its pixel cache).
 *
 * `go_back` returns FALSE when there is nothing to go back to: then the
 * phone goes home and the app stays open. All of it does nothing on a PC. */
#ifndef NEXA_PHONE_UI_H
#define NEXA_PHONE_UI_H
#include <glib/gstdio.h>
#include <gtk/gtk.h>
#include <string.h>
#include <sys/stat.h>

typedef gboolean (*nexa_phone_back)(void);
static inline void nexa_phone_scroll(GtkWidget *w);
static inline GtkWidget *nexa_phone_window(GtkWidget *win, nexa_phone_back back);
static inline void nexa_phone_page(GtkWidget *win, const char *title, gboolean back);

/* The session runs on a phone (nexa-desktop sets this). */
static inline gboolean nexa_phone(void) { return !g_strcmp0(g_getenv("NEXA_PHONE"), "1"); }

/* phone.py's stylesheet, which the session keeps beside the theme's
 * (nexa_common/themes.py), one level above the app's own. */
static inline void nexa_phone_css(void)
{
    static gboolean done;
    if (done) return;
    done = TRUE;
    char *path = g_build_filename(g_get_user_config_dir(), "gtk-3.0", "nexa-phone.css", NULL);
    GtkCssProvider *css = gtk_css_provider_new(), *more = gtk_css_provider_new(), *names = gtk_css_provider_new();
    if (g_file_test(path, G_FILE_TEST_EXISTS)) gtk_css_provider_load_from_path(css, path, NULL);
    gtk_css_provider_load_from_data(more,
        "headerbar, headerbar.nexa-titlebar { background-image: none; background-color: @nexa_bg_deep; border: none; box-shadow: none; }"
        "window { background-color: @nexa_bg_deep; }"
        "label { font-size: 14.5px; }"
        ".heading { font-size: 20px; } .title { font-size: 17px; } .sub, .note, .dim, .nx-note { font-size: 13px; }"
        ".nx-heading { font-size: 20px; } .nx-display { font-size: 58px; }"
        "button.titlebutton { min-width: 0; min-height: 0; padding: 0; }", -1, NULL);
    /* what the apps call the things phone.py's names are for */
    gtk_css_provider_load_from_data(names,
        "messagedialog.background { border: 1px solid alpha(@nexa_text_strong, 0.18); }"
        "button.primary, button.nx-primary { background-color: @nexa_accent; color: @nexa_on_accent; font-weight: 700; }"
        "button.primary label, button.nx-primary label { color: @nexa_on_accent; }"
        "button.primary:disabled { background-color: alpha(@nexa_text_strong, 0.05); }"
        "button.primary:disabled label { color: alpha(@nexa_text_strong, 0.34); }"
        "button.danger-text, button.danger-text label { color: @nexa_crit; }"
        "button.nav { background-color: transparent; }"
        "button.nav label { color: @nexa_muted; }"
        "button.nav.on { background-color: @nexa_text_strong; }"
        "button.nav.on label { color: @nexa_bg_deep; }"
        "button.folder { background-color: transparent; padding: 0 4px; }"
        ".entry-row, .choice { border-radius: 16px; }"
        "switch slider, scale slider { background-image: none; background-color: #ffffff; border: none; }", -1, NULL);
    GdkScreen *s = gdk_screen_get_default();
    gtk_style_context_add_provider_for_screen(s, GTK_STYLE_PROVIDER(more), GTK_STYLE_PROVIDER_PRIORITY_USER + 2);
    gtk_style_context_add_provider_for_screen(s, GTK_STYLE_PROVIDER(css), GTK_STYLE_PROVIDER_PRIORITY_USER + 3);
    gtk_style_context_add_provider_for_screen(s, GTK_STYLE_PROVIDER(names), GTK_STYLE_PROVIDER_PRIORITY_USER + 4);
    g_object_unref(names);
    g_object_unref(css);
    g_object_unref(more);
    g_free(path);
}

static inline void nexa_phone_class(GtkWidget *w, const char *name) { gtk_style_context_add_class(gtk_widget_get_style_context(w), name); }

/* What nexa-hive is told: "home", or "here" when the app went back itself. */
static inline void nexa_phone_tell(const char *what)
{
    char *path = g_build_filename(g_get_user_runtime_dir(), "nexa-back", NULL);
    g_file_set_contents(path, what, -1, NULL);
    g_free(path);
}

static inline void nexa_phone_go_back(GtkWidget *win)
{
    nexa_phone_back back = (nexa_phone_back)g_object_get_data(G_OBJECT(win), "nexa-back");
    GtkWidget *f = gtk_window_get_focus(GTK_WINDOW(win)), *over = f ? gtk_widget_get_ancestor(f, GTK_TYPE_POPOVER) : NULL;
    if (over) gtk_popover_popdown(GTK_POPOVER(over));
    else if (GTK_IS_DIALOG(win)) gtk_dialog_response(GTK_DIALOG(win), GTK_RESPONSE_DELETE_EVENT);
    else if (g_object_get_data(G_OBJECT(win), "nexa-closes")) gtk_window_close(GTK_WINDOW(win));
    else if (!back || !back()) {
        nexa_phone_tell("home");
        return;
    }
    nexa_phone_tell("here");
}
static inline gboolean nexa_phone_later_back(gpointer win)
{
    nexa_phone_go_back(win);
    g_object_unref(win);
    return G_SOURCE_REMOVE;
}
static inline gboolean nexa_phone_on_key(GtkWidget *w, GdkEventKey *e, gpointer d)
{
    (void)d;
    if (e->keyval != GDK_KEY_Back) {
        g_object_set_data(G_OBJECT(w), "nexa-used", w);
        return FALSE;
    }
    g_idle_add(nexa_phone_later_back, g_object_ref(w));
    return TRUE;
}
static inline gboolean nexa_phone_on_press(GtkWidget *w, GdkEventButton *e, gpointer d)
{
    (void)e; (void)d;
    g_object_set_data(G_OBJECT(w), "nexa-used", w);
    return FALSE;
}
static inline void nexa_phone_on_back(GtkButton *b, gpointer win) { (void)b; nexa_phone_go_back(win); }

static inline gboolean nexa_phone_field(GtkWidget *w) { return w && (GTK_IS_EDITABLE(w) || GTK_IS_TEXT_VIEW(w)); }

/* The keyboard takes half the screen: the field it is for moves above it. */
static inline gboolean nexa_phone_show_field(gpointer win)
{
    GtkWidget *w = gtk_window_get_focus(GTK_WINDOW(win)), *sc = nexa_phone_field(w) ? gtk_widget_get_ancestor(w, GTK_TYPE_SCROLLED_WINDOW) : NULL;
    int x, y;
    if (sc && !GTK_IS_TEXT_VIEW(w) && gtk_widget_translate_coordinates(w, sc, 0, 0, &x, &y)) {
        GtkAdjustment *a = gtk_scrolled_window_get_vadjustment(GTK_SCROLLED_WINDOW(sc));
        double high = gtk_widget_get_allocated_height(w), room = gtk_widget_get_allocated_height(sc), at = gtk_adjustment_get_value(a);
        if (y < 28) gtk_adjustment_set_value(a, at + y - 28);  /* with its name over it */
        else if (y + high + 12 > room) gtk_adjustment_set_value(a, at + y + high + 12 - room);
    }
    g_object_unref(win);
    return G_SOURCE_REMOVE;
}
static inline void nexa_phone_on_size(GtkWidget *win, GtkAllocation *a, gpointer d)
{
    (void)d;
    int was = GPOINTER_TO_INT(g_object_get_data(G_OBJECT(win), "nexa-high"));
    g_object_set_data(G_OBJECT(win), "nexa-high", GINT_TO_POINTER(a->height));
    if (a->height < was) g_idle_add(nexa_phone_show_field, g_object_ref(win));
}

/* An app opens to be looked at: its first field waits for a tap, or the
 * keyboard would be there at once. */
static inline void nexa_phone_on_focus(GtkWindow *win, GtkWidget *w, gpointer d)
{
    (void)w; (void)d;
    GtkWidget *f = gtk_window_get_focus(win);
    if (!nexa_phone_field(f)) return;
    if (!g_object_get_data(G_OBJECT(win), "nexa-used")) gtk_window_set_focus(win, NULL);
    else g_idle_add(nexa_phone_show_field, g_object_ref(win));
}
/* After another page: GTK gives its first field the cursor; nobody asked. */
static inline void nexa_phone_stop_writing(GtkWidget *win)
{
    if (nexa_phone_field(gtk_window_get_focus(GTK_WINDOW(win)))) gtk_window_set_focus(GTK_WINDOW(win), NULL);
}

/* Dialogs the app makes get the way back too. */
static inline gboolean nexa_phone_on_map(GSignalInvocationHint *h, guint n, const GValue *v, gpointer d)
{
    (void)h; (void)n; (void)d;
    GtkWidget *w = g_value_get_object(v);
    if (GTK_IS_DIALOG(w) && !g_object_get_data(G_OBJECT(w), "nexa-phone")) {
        g_object_set_data(G_OBJECT(w), "nexa-phone", w);
        g_signal_connect(w, "key-press-event", G_CALLBACK(nexa_phone_on_key), NULL);
    }
    return TRUE;
}

/* The page's name, large; `back`: with the way back. */
static inline void nexa_phone_page(GtkWidget *win, const char *title, gboolean back)
{
    GtkWidget *l = g_object_get_data(G_OBJECT(win), "nexa-title"), *b = g_object_get_data(G_OBJECT(win), "nexa-back-button");
    if (!l) return;
    gtk_label_set_text(GTK_LABEL(l), title);
    GtkStyleContext *c = gtk_widget_get_style_context(l);
    if (back) gtk_style_context_add_class(c, "small");
    else gtk_style_context_remove_class(c, "small");
    gtk_widget_set_visible(b, back);
}

/* The window's bar. More can be packed at its end (gtk_header_bar_pack_end). */
static inline GtkWidget *nexa_phone_window(GtkWidget *win, nexa_phone_back back)
{
    static gboolean hooked;
    nexa_phone_css();
    if (!hooked) {
        hooked = TRUE;
        g_type_ensure(GTK_TYPE_DIALOG);
        g_signal_add_emission_hook(g_signal_lookup("map", GTK_TYPE_WIDGET), 0, nexa_phone_on_map, NULL, NULL);
    }
    GtkWidget *bar = gtk_header_bar_new(), *b = gtk_button_new_from_icon_name("go-previous-symbolic", GTK_ICON_SIZE_LARGE_TOOLBAR), *l = gtk_label_new("");
    gtk_header_bar_set_show_close_button(GTK_HEADER_BAR(bar), FALSE);
    gtk_header_bar_set_custom_title(GTK_HEADER_BAR(bar), gtk_box_new(GTK_ORIENTATION_HORIZONTAL, 0));
    nexa_phone_class(bar, "nexa-titlebar");
    nexa_phone_class(b, "nexa-phone-back");
    nexa_phone_class(l, "nexa-phone-title");
    gtk_widget_set_tooltip_text(b, "Back");
    gtk_widget_set_can_focus(b, FALSE);
    gtk_label_set_xalign(GTK_LABEL(l), 0);
    gtk_label_set_ellipsize(GTK_LABEL(l), PANGO_ELLIPSIZE_END);
    gtk_widget_show(gtk_bin_get_child(GTK_BIN(b)));
    gtk_widget_set_no_show_all(b, TRUE);
    gtk_header_bar_pack_start(GTK_HEADER_BAR(bar), b);
    gtk_header_bar_pack_start(GTK_HEADER_BAR(bar), l);
    g_signal_connect(b, "clicked", G_CALLBACK(nexa_phone_on_back), win);
    g_object_set_data(G_OBJECT(win), "nexa-title", l);
    g_object_set_data(G_OBJECT(win), "nexa-back-button", b);
    g_object_set_data(G_OBJECT(win), "nexa-back", (gpointer)back);
    g_object_set_data(G_OBJECT(win), "nexa-phone", win);
    g_signal_connect(win, "key-press-event", G_CALLBACK(nexa_phone_on_key), NULL);
    gtk_widget_add_events(win, GDK_BUTTON_PRESS_MASK);
    g_signal_connect(win, "button-press-event", G_CALLBACK(nexa_phone_on_press), NULL);
    g_signal_connect_after(win, "set-focus", G_CALLBACK(nexa_phone_on_focus), NULL);
    g_signal_connect(win, "size-allocate", G_CALLBACK(nexa_phone_on_size), NULL);
    gtk_window_set_titlebar(GTK_WINDOW(win), bar);
    return bar;
}

/* ---- choosing a file: the newest ones in these folders as a list to tap
 * (GTK's own chooser is made for a PC). NULL, or the path to g_free ---- */
typedef struct {
    char *path;
    gint64 when;
} nexa_phone_file;
static inline gint nexa_phone_newest(gconstpointer a, gconstpointer b)
{
    gint64 x = ((const nexa_phone_file *)a)->when, y = ((const nexa_phone_file *)b)->when;
    return (y > x) - (y < x);
}
static inline void nexa_phone_find(GArray *out, const char *dir, int depth)
{
    GDir *d = dir ? g_dir_open(dir, 0, NULL) : NULL;
    const char *n;
    while (d && (n = g_dir_read_name(d)) && out->len < 2000) {
        if (*n == '.') continue;
        char *p = g_build_filename(dir, n, NULL);
        GStatBuf st;
        memset(&st, 0, sizeof st);
        if (g_lstat(p, &st) == 0 && S_ISDIR(st.st_mode) && depth < 4) nexa_phone_find(out, p, depth + 1);
        else if (S_ISREG(st.st_mode)) {
            nexa_phone_file f = {g_strdup(p), st.st_mtime};
            g_array_append_val(out, f);
        }
        g_free(p);
    }
    if (d) g_dir_close(d);
}
static inline void nexa_phone_picked(GtkListBox *l, GtkListBoxRow *row, gpointer d)
{
    (void)l;
    g_object_set_data(G_OBJECT(d), "nexa-row", row);
    gtk_dialog_response(GTK_DIALOG(d), GTK_RESPONSE_ACCEPT);
}
static inline char *nexa_phone_pick(const char *title, const char *const *dirs)
{
    GArray *files = g_array_new(FALSE, FALSE, sizeof(nexa_phone_file));
    for (; *dirs; dirs++) nexa_phone_find(files, *dirs, 0);
    g_array_sort(files, nexa_phone_newest);
    GtkWidget *d = gtk_dialog_new();
    nexa_phone_window(d, NULL);
    nexa_phone_page(d, title, TRUE);
    /* A page of its own, over the whole screen: not transient for the window
     * that asks, or it would float in the middle. */
    GtkWidget *sc = gtk_scrolled_window_new(NULL, NULL), *list = gtk_list_box_new();
    gtk_scrolled_window_set_policy(GTK_SCROLLED_WINDOW(sc), GTK_POLICY_NEVER, GTK_POLICY_AUTOMATIC);
    gtk_container_add(GTK_CONTAINER(sc), list);
    nexa_phone_scroll(sc);
    gtk_box_pack_start(GTK_BOX(gtk_dialog_get_content_area(GTK_DIALOG(d))), sc, TRUE, TRUE, 0);
    for (guint i = 0; i < files->len && i < 300; i++) {
        nexa_phone_file *f = &g_array_index(files, nexa_phone_file, i);
        char *name = g_path_get_basename(f->path), *dir = g_path_get_dirname(f->path), *in = g_path_get_basename(dir);
        GtkWidget *box = gtk_box_new(GTK_ORIENTATION_VERTICAL, 1), *a = gtk_label_new(name), *b = gtk_label_new(in);
        gtk_label_set_xalign(GTK_LABEL(a), 0);
        gtk_label_set_xalign(GTK_LABEL(b), 0);
        gtk_label_set_ellipsize(GTK_LABEL(a), PANGO_ELLIPSIZE_MIDDLE);
        nexa_phone_class(b, "sub");
        gtk_box_pack_start(GTK_BOX(box), a, FALSE, FALSE, 0);
        gtk_box_pack_start(GTK_BOX(box), b, FALSE, FALSE, 0);
        g_object_set(box, "margin", 6, NULL);
        gtk_container_add(GTK_CONTAINER(list), box);
        g_free(name);
        g_free(dir);
        g_free(in);
    }
    if (!files->len) {
        GtkWidget *none = gtk_label_new("There is nothing here yet.");
        g_object_set(none, "margin", 24, NULL);
        gtk_list_box_set_placeholder(GTK_LIST_BOX(list), none);
        gtk_widget_show(none);
    }
    g_signal_connect(list, "row-activated", G_CALLBACK(nexa_phone_picked), d);
    gtk_widget_show_all(d);
    char *out = NULL;
    if (gtk_dialog_run(GTK_DIALOG(d)) == GTK_RESPONSE_ACCEPT) {
        GtkListBoxRow *row = g_object_get_data(G_OBJECT(d), "nexa-row");
        int i = row ? gtk_list_box_row_get_index(row) : -1;
        if (i >= 0 && i < (int)files->len) out = g_strdup(g_array_index(files, nexa_phone_file, i).path);
    }
    gtk_widget_destroy(d);
    for (guint i = 0; i < files->len; i++) g_free(g_array_index(files, nexa_phone_file, i).path);
    g_array_free(files, TRUE);
    return out;
}

/* ---- sliding with the finger anywhere on a list, not only on a touch
 * screen (GTK does that): in QEMU the pointer is the finger ---- */
typedef struct {
    double at, dy, v;
    gint64 t;
    gboolean on, off;
    guint fling;
} nexa_phone_drag;

static inline void nexa_phone_drag_begin(GtkGestureDrag *g, double x, double y, gpointer d)
{
    (void)x; (void)y;
    nexa_phone_drag *s = d;
    GtkWidget *w = gtk_event_controller_get_widget(GTK_EVENT_CONTROLLER(g));
    const GdkEvent *e = gtk_gesture_get_last_event(GTK_GESTURE(g), gtk_gesture_single_get_current_sequence(GTK_GESTURE_SINGLE(g)));
    GdkDevice *dev = e ? gdk_event_get_source_device(e) : NULL;
    if (s->fling) g_source_remove(s->fling);
    s->fling = 0;
    s->on = FALSE;
    s->off = dev && gdk_device_get_source(dev) == GDK_SOURCE_TOUCHSCREEN;
    s->at = gtk_adjustment_get_value(gtk_scrolled_window_get_vadjustment(GTK_SCROLLED_WINDOW(w)));
    s->dy = s->v = 0;
    s->t = g_get_monotonic_time();
}
static inline void nexa_phone_drag_update(GtkGestureDrag *g, double dx, double dy, gpointer d)
{
    nexa_phone_drag *s = d;
    GtkWidget *w = gtk_event_controller_get_widget(GTK_EVENT_CONTROLLER(g));
    GtkAdjustment *a = gtk_scrolled_window_get_vadjustment(GTK_SCROLLED_WINDOW(w));
    if (s->off) return;
    if (!s->on) {
        if (ABS(dx) < 10 && ABS(dy) < 10) return;
        if (ABS(dx) > ABS(dy) || gtk_adjustment_get_upper(a) - gtk_adjustment_get_page_size(a) < 1) {
            s->off = TRUE;
            return;
        }
        s->on = TRUE;
        gtk_gesture_set_state(GTK_GESTURE(g), GTK_EVENT_SEQUENCE_CLAIMED);
    }
    gint64 now = g_get_monotonic_time();
    double dt = MAX((now - s->t) / 1e6, 0.004);
    s->v = 0.6 * s->v + 0.4 * (dy - s->dy) / dt;
    s->t = now;
    s->dy = dy;
    gtk_adjustment_set_value(a, s->at - dy);
}
static inline gboolean nexa_phone_fling(gpointer w)
{
    nexa_phone_drag *s = g_object_get_data(G_OBJECT(w), "nexa-drag");
    GtkAdjustment *a = gtk_scrolled_window_get_vadjustment(GTK_SCROLLED_WINDOW(w));
    gtk_adjustment_set_value(a, gtk_adjustment_get_value(a) - s->v * 0.016);
    s->v *= 0.94;
    if (ABS(s->v) > 25) return G_SOURCE_CONTINUE;
    s->fling = 0;
    return G_SOURCE_REMOVE;
}
static inline void nexa_phone_drag_end(GtkGestureDrag *g, double dx, double dy, gpointer d)
{
    (void)dx; (void)dy;
    nexa_phone_drag *s = d;
    if (s->on && g_get_monotonic_time() - s->t < 120000)
        s->fling = g_timeout_add(16, nexa_phone_fling, gtk_event_controller_get_widget(GTK_EVENT_CONTROLLER(g)));
}
static inline void nexa_phone_drag_free(gpointer d)
{
    nexa_phone_drag *s = d;
    if (s->fling) g_source_remove(s->fling);
    g_free(s);
}
static inline void nexa_phone_scroll(GtkWidget *w)
{
    if (!nexa_phone() || g_object_get_data(G_OBJECT(w), "nexa-drag")) return;
    nexa_phone_drag *s = g_new0(nexa_phone_drag, 1);
    GtkGesture *g = gtk_gesture_drag_new(w);
    g_object_set_data_full(G_OBJECT(w), "nexa-drag", s, nexa_phone_drag_free);
    g_object_set_data_full(G_OBJECT(w), "nexa-gesture", g, g_object_unref);
    gtk_event_controller_set_propagation_phase(GTK_EVENT_CONTROLLER(g), GTK_PHASE_CAPTURE);
    g_signal_connect(g, "drag-begin", G_CALLBACK(nexa_phone_drag_begin), s);
    g_signal_connect(g, "drag-update", G_CALLBACK(nexa_phone_drag_update), s);
    g_signal_connect(g, "drag-end", G_CALLBACK(nexa_phone_drag_end), s);
}
#endif
