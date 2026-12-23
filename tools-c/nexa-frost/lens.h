/* The glass lens on Hyprland (tools-cpp/nexa-hypr, nexa-lens.so): a panel
 * tells the plugin where its glass is, as polygons in its own window's
 * coordinates, and Hyprland's blur behind it then bends near their edges.
 *
 *   GString *s = nexa_lens_begin("nexa-orbit");
 *   nexa_lens_shape(s, xy, 6);           // x0 y0 x1 y1 ... (3 to 8 points)
 *   nexa_lens_send(&my_lens, s);         // takes s
 *
 * No shapes: the panel's lens off (send that while it moves, or as it
 * closes). Sent only when it changed; nothing on Sway; without the plugin
 * (an "unknown dispatcher" answer) it tries again at most every 5 s.
 * Header-only (Orbit, Deck). */
#ifndef NEXA_LENS_H
#define NEXA_LENS_H

#include <glib.h>
#include <math.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <unistd.h>

#define NEXA_LENS_MAX_SHAPES 16
#define NEXA_LENS_MAX_POINTS 64

struct nexa_lens {
    char *last;          /* the last message Hyprland took */
    char *failed;        /* the last one it didn't, and when */
    gint64 failed_at;
    int points, shapes;  /* in the message being built */
};

static inline GString *nexa_lens_begin(const char *layer)
{
    GString *s = g_string_new("dispatch nexalens layer=");
    for (const char *p = layer; *p; p++)
        if (g_ascii_isalnum(*p) || *p == '-' || *p == '_') g_string_append_c(s, *p);
    return s;
}

/* n points, xy[2*i], xy[2*i+1]. Too many for the plugin: left out. */
static inline void nexa_lens_shape(GString *s, const double *xy, int n)
{
    if (n < 3 || n > 8) return;
    int points = 0, shapes = 0;
    for (const char *p = s->str; *p; p++) points += *p == ',', shapes += *p == ';';
    if (shapes >= NEXA_LENS_MAX_SHAPES || points + n > NEXA_LENS_MAX_POINTS) return;
    for (int i = 0; i < n; i++)
        if (!isfinite(xy[2 * i]) || !isfinite(xy[2 * i + 1])) return;
    for (int i = 0; i < n; i++) g_string_append_printf(s, " %.1f,%.1f", xy[2 * i], xy[2 * i + 1]);
    g_string_append_c(s, ';');
}

static inline char *nexa_lens_hypr(const char *msg)
{
    const char *sig = g_getenv("HYPRLAND_INSTANCE_SIGNATURE"), *run = g_getenv("XDG_RUNTIME_DIR");
    if (!sig || !run || strchr(sig, '/')) return NULL;
    struct sockaddr_un a = {.sun_family = AF_UNIX};
    if (snprintf(a.sun_path, sizeof a.sun_path, "%s/hypr/%s/.socket.sock", run, sig) >= (int)sizeof a.sun_path) return NULL;
    int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC, 0);
    if (fd < 0) return NULL;
    if (connect(fd, (struct sockaddr *)&a, sizeof a) < 0 || write(fd, msg, strlen(msg)) != (ssize_t)strlen(msg)) {
        close(fd);
        return NULL;
    }
    char buf[256];
    ssize_t n = read(fd, buf, sizeof buf - 1);
    close(fd);
    if (n < 0) return NULL;
    buf[n] = 0;
    return g_strdup(buf);
}

static inline void nexa_lens_send(struct nexa_lens *l, GString *s)
{
    char *msg = g_string_free(s, FALSE);
    if (!g_getenv("HYPRLAND_INSTANCE_SIGNATURE") || (l->last && !strcmp(l->last, msg)) ||
        (l->failed && !strcmp(l->failed, msg) && g_get_monotonic_time() - l->failed_at < 5 * G_USEC_PER_SEC)) {
        g_free(msg);
        return;
    }
    char *r = nexa_lens_hypr(msg);
    if (r && !strcmp(r, "ok")) {
        g_free(l->last);
        l->last = msg;
        g_clear_pointer(&l->failed, g_free);
    } else {
        g_free(l->failed);
        l->failed = msg;
        l->failed_at = g_get_monotonic_time();
    }
    g_free(r);
}

#endif
