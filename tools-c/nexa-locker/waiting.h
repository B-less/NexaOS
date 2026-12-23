/* What arrived while the screen was locked, from nexa-signald's "glance".
 * The service decides how much the lock screen may see (Settings >
 * Notifications > On the lock screen): names and counts, the words too, or
 * nothing. Never blocks: the socket is read from the lock screen's own
 * poll loop, so a stuck service can't stop anyone typing a password. */
#ifndef NEXA_LOCKER_WAITING_H
#define NEXA_LOCKER_WAITING_H

#include <fcntl.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>

#include "json.h"

#define WAIT_APPS 4
#define WAIT_BUF 16384

struct waiting_app {
    char app[72], summary[240], body[160];
    int count, critical;
    double shown_at;   /* when this app's tab first appeared (it slides in) */
};

struct waiting {
    struct waiting_app app[WAIT_APPS];
    int n, total, apps;
    /* the request in flight */
    int fd;
    size_t got;
    double asked_at;
    char buf[WAIT_BUF];
};

static inline void waiting_close(struct waiting *w)
{
    if (w->fd >= 0) close(w->fd);
    w->fd = -1;
    w->got = 0;
}

/* Ask for what came since `since`; the answer arrives on w->fd. */
static inline void waiting_ask(struct waiting *w, time_t since, double now)
{
    if (w->fd >= 0) return;
    struct sockaddr_un a = {.sun_family = AF_UNIX};
    const char *p = getenv("NEXA_SIGNALS_SOCKET"), *run = getenv("XDG_RUNTIME_DIR");
    int len = p && *p ? snprintf(a.sun_path, sizeof a.sun_path, "%s", p)
                      : snprintf(a.sun_path, sizeof a.sun_path, "%s/nexa-signals.sock", run ? run : "/nonexistent");
    if (len < 0 || (size_t)len >= sizeof a.sun_path) return;
    int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
    if (fd < 0) return;
    char req[96];
    int n = snprintf(req, sizeof req, "{\"cmd\": \"glance\", \"since\": %lld}\n", (long long)since);
    if (connect(fd, (struct sockaddr *)&a, sizeof a) < 0 || send(fd, req, (size_t)n, MSG_NOSIGNAL) != n) {
        close(fd);
        return;
    }
    w->fd = fd;
    w->got = 0;
    w->asked_at = now;
}

/* A string as one line of valid UTF-8 (cut where it no longer fits). */
static inline void waiting_copy(char *out, size_t cap, const char *s)
{
    size_t n = strlen(s);
    if (n >= cap) {
        n = cap - 1;
        while (n && ((unsigned char)s[n] & 0xC0) == 0x80) n--;
    }
    memcpy(out, s, n);
    out[n] = 0;
    for (char *c = out; *c; c++)
        if ((unsigned char)*c < 0x20) *c = ' ';
}

/* One answer line (modified in place). 1 if what's shown changed. */
static inline int waiting_apply(struct waiting *w, char *line, double now)
{
    struct jdoc d = {0};
    if (json_parse(&d, line) != 0 || json_num(&d, 0, "ok", 0) == 0) {
        json_free(&d);
        return 0;
    }
    struct waiting_app app[WAIT_APPS];
    memset(app, 0, sizeof app);
    int n = 0;
    int items = json_get(&d, 0, "items");
    for (int e = items >= 0 ? d.n[items].child : -1; e >= 0 && n < WAIT_APPS; e = d.n[e].next) {
        struct waiting_app *a = &app[n];
        waiting_copy(a->app, sizeof a->app, json_str(&d, e, "app", ""));
        waiting_copy(a->summary, sizeof a->summary, json_str(&d, e, "summary", ""));
        waiting_copy(a->body, sizeof a->body, json_str(&d, e, "body", ""));
        a->count = (int)json_num(&d, e, "count", 1);
        a->critical = json_num(&d, e, "critical", 0) != 0;
        a->shown_at = now + 0.06 * n;
        for (int i = 0; i < w->n; i++)
            if (!strcmp(w->app[i].app, a->app)) a->shown_at = w->app[i].shown_at;
        n++;
    }
    int total = (int)json_num(&d, 0, "total", 0), apps = (int)json_num(&d, 0, "apps", 0);
    json_free(&d);
    int changed = n != w->n || total != w->total || apps != w->apps || memcmp(app, w->app, sizeof app) != 0;
    memcpy(w->app, app, sizeof app);
    w->n = n;
    w->total = total;
    w->apps = apps;
    return changed;
}

/* w->fd is readable. 1 if what's shown changed. */
static inline int waiting_read(struct waiting *w, double now)
{
    ssize_t r = read(w->fd, w->buf + w->got, sizeof w->buf - 1 - w->got);
    if (r <= 0) {
        waiting_close(w);
        return 0;
    }
    w->got += (size_t)r;
    w->buf[w->got] = 0;
    char *nl = strchr(w->buf, '\n');
    if (!nl) {
        if (w->got >= sizeof w->buf - 1) waiting_close(w);
        return 0;
    }
    *nl = 0;
    int changed = waiting_apply(w, w->buf, now);
    waiting_close(w);
    return changed;
}

#endif
