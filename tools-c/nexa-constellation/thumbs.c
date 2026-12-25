#include "thumbs.h"

#include <gio/gio.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#define MAX_T 64
#define PICKED_EVERY 1.5   /* s: the picked window caught again */
#define OTHERS_EVERY 6.0   /* s: every other window */
#define FAILED_WAIT 5.0    /* s: before trying a window that failed again */
#define CAPTURE_WAIT 2     /* s: then the capture is stopped */
#define STEP_MS 250

struct thumb {
    unsigned long id;
    char capture[64];
    cairo_surface_t *pic;
    double at, failed_at;  /* monotonic s; 0 = never */
};

static struct {
    struct thumb t[MAX_T];
    int n, on;
    unsigned long picked;
    GSubprocess *job;
    unsigned long job_id;
    guint step, job_timeout;
    void (*changed)(unsigned long id, int first);
} T;

static double now_s(void) { return g_get_monotonic_time() / 1e6; }

static const char *grim(void)
{
    const char *g = g_getenv("NEXA_GRIM");
    return g ? g : "grim";
}

static int find(unsigned long id)
{
    for (int i = 0; i < T.n; i++)
        if (T.t[i].id == id) return i;
    return -1;
}

/* "P6 <w> <h> 255" with whitespace (and # comments) between, one
 * whitespace byte, then w*h RGB triples. */
static int ppm_int(const guint8 *b, gsize n, gsize *at, long *out)
{
    for (;;) {
        while (*at < n && g_ascii_isspace(b[*at])) (*at)++;
        if (*at < n && b[*at] == '#') {
            while (*at < n && b[*at] != '\n') (*at)++;
            continue;
        }
        break;
    }
    long v = 0;
    gsize start = *at;
    while (*at < n && g_ascii_isdigit(b[*at]) && *at - start < 7) v = v * 10 + (b[(*at)++] - '0');
    if (*at == start || (*at < n && g_ascii_isdigit(b[*at]))) return -1;
    *out = v;
    return 0;
}

cairo_surface_t *thumbs_from_ppm(const guint8 *b, gsize n)
{
    if (!b || n < 2 || b[0] != 'P' || b[1] != '6') return NULL;
    gsize at = 2;
    long w, h, max;
    if (ppm_int(b, n, &at, &w) || ppm_int(b, n, &at, &h) || ppm_int(b, n, &at, &max)) return NULL;
    if (w < 1 || h < 1 || w > THUMB_MAX_PX || h > THUMB_MAX_PX || max != 255) return NULL;
    if (at >= n || !g_ascii_isspace(b[at])) return NULL;
    at++;
    if (n - at < (gsize)w * (gsize)h * 3) return NULL;
    cairo_surface_t *s = cairo_image_surface_create(CAIRO_FORMAT_RGB24, (int)w, (int)h);
    if (cairo_surface_status(s) != CAIRO_STATUS_SUCCESS) {
        cairo_surface_destroy(s);
        return NULL;
    }
    cairo_surface_flush(s);
    guint8 *px = cairo_image_surface_get_data(s);
    int stride = cairo_image_surface_get_stride(s);
    const guint8 *src = b + at;
    for (long y = 0; y < h; y++) {
        guint32 *row = (guint32 *)(px + y * stride);
        for (long x = 0; x < w; x++, src += 3) row[x] = 0xff000000u | (guint32)src[0] << 16 | (guint32)src[1] << 8 | src[2];
    }
    cairo_surface_mark_dirty(s);
    return s;
}

void thumbs_on_change(void (*cb)(unsigned long id, int first)) { T.changed = cb; }

cairo_surface_t *thumbs_get(unsigned long id)
{
    int i = find(id);
    return i >= 0 ? T.t[i].pic : NULL;
}

void thumbs_set_windows(const unsigned long *ids, const char *const *capture, int n)
{
    struct thumb keep[MAX_T];
    int nk = 0;
    for (int k = 0; k < n && nk < MAX_T; k++) {
        int i = find(ids[k]);
        struct thumb t = {.id = ids[k]};
        if (i >= 0) {
            t = T.t[i];
            T.t[i].pic = NULL;  /* moved */
            T.t[i].id = 0;
        }
        const char *c = capture && capture[k] ? capture[k] : "";
        if (strcmp(t.capture, c)) {  /* a new id: a new window behind it */
            snprintf(t.capture, sizeof t.capture, "%s", c);
            t.failed_at = 0;
        }
        keep[nk++] = t;
    }
    for (int i = 0; i < T.n; i++)
        if (T.t[i].pic) cairo_surface_destroy(T.t[i].pic);
    memcpy(T.t, keep, sizeof keep[0] * (size_t)nk);
    T.n = nk;
}

/* Only letters and digits: it goes on grim's command line. */
static int capture_ok(const char *c)
{
    if (!*c) return 0;
    for (const char *p = c; *p; p++)
        if (!g_ascii_isalnum(*p)) return 0;
    return 1;
}

static gboolean capture_too_slow(gpointer d)
{
    T.job_timeout = 0;
    if (T.job) g_subprocess_force_exit(T.job);
    return G_SOURCE_REMOVE;
}

static void start_next(void);

static void capture_done(GObject *src, GAsyncResult *res, gpointer d)
{
    GBytes *out = NULL;
    GError *err = NULL;
    GSubprocess *p = G_SUBPROCESS(src);
    gboolean ok = g_subprocess_communicate_finish(p, res, &out, NULL, &err) && g_subprocess_get_if_exited(p) &&
                  g_subprocess_get_exit_status(p) == 0;
    g_clear_error(&err);
    if (T.job_timeout) g_source_remove(T.job_timeout);
    T.job_timeout = 0;
    int i = find(T.job_id), first = 0, got = 0;
    cairo_surface_t *pic = NULL;
    if (ok && out) {
        gsize n;
        const guint8 *b = g_bytes_get_data(out, &n);
        pic = thumbs_from_ppm(b, n);
    }
    if (out) g_bytes_unref(out);
    if (i >= 0) {
        if (pic) {
            first = !T.t[i].pic;
            if (T.t[i].pic) cairo_surface_destroy(T.t[i].pic);
            T.t[i].pic = pic;
            T.t[i].at = now_s();
            T.t[i].failed_at = 0;
            pic = NULL;
            got = 1;
        } else
            T.t[i].failed_at = now_s();
    }
    if (pic) cairo_surface_destroy(pic);
    g_object_unref(T.job);
    T.job = NULL;
    if (got && T.changed) T.changed(T.job_id, first);
    if (T.on) start_next();  /* the ones never caught yet: straight on */
}

/* The window most in need of a new picture, or -1. `fresh`: only ones
 * never caught yet. */
static int most_due(int fresh)
{
    double now = now_s();
    int best = -1;
    double best_late = 0;
    for (int i = 0; i < T.n; i++) {
        struct thumb *t = &T.t[i];
        if (!capture_ok(t->capture) || (t->failed_at && now - t->failed_at < FAILED_WAIT)) continue;
        if (fresh && t->at) continue;
        double every = t->id == T.picked ? PICKED_EVERY : OTHERS_EVERY;
        double late = t->at ? now - t->at - every : 1e6 + (t->id == T.picked);  /* never: first, the picked one before the rest */
        if (late >= 0 && (best < 0 || late > best_late)) best = i, best_late = late;
    }
    return best;
}

double thumbs_scale = THUMB_SCALE;

static void capture(int i)
{
    char scale[16];
    g_ascii_formatd(scale, sizeof scale, "%.2f", thumbs_scale);
    const char *argv[] = {grim(), "-T", T.t[i].capture, "-s", scale, "-t", "ppm", "-", NULL};
    GError *err = NULL;
    T.job = g_subprocess_newv(argv, G_SUBPROCESS_FLAGS_STDOUT_PIPE | G_SUBPROCESS_FLAGS_STDERR_SILENCE, &err);
    if (!T.job) {  /* no grim: no previews */
        g_clear_error(&err);
        for (int k = 0; k < T.n; k++) T.t[k].failed_at = now_s();
        return;
    }
    T.job_id = T.t[i].id;
    T.job_timeout = g_timeout_add_seconds(CAPTURE_WAIT, capture_too_slow, NULL);
    g_subprocess_communicate_async(T.job, NULL, NULL, capture_done, NULL);
}

static void start_next(void)
{
    if (T.job || !T.on || !*grim()) return;
    int i = most_due(1);
    if (i >= 0) capture(i);
}

static gboolean step(gpointer d)
{
    if (!T.on) {
        T.step = 0;
        return G_SOURCE_REMOVE;
    }
    if (!T.job && *grim()) {
        int i = most_due(0);
        if (i >= 0) capture(i);
    }
    return G_SOURCE_CONTINUE;
}

void thumbs_pick(unsigned long picked) { T.picked = picked; }

void thumbs_run(int on, unsigned long picked)
{
    T.picked = picked;
    if (on == T.on) return;
    T.on = on;
    if (on) {
        start_next();
        if (!T.step) T.step = g_timeout_add(STEP_MS, step, NULL);
    } else if (T.step) {
        g_source_remove(T.step);
        T.step = 0;
    }
}
