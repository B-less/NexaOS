/* Calls and alarms while a phone is locked. nexa-remind (phone-apps/
 * nexa_pocket/desk.py) knows of them and answers on a socket only this user
 * can open; this shows what it says and sends it what is tapped. Never
 * blocks, and nothing here is needed to unlock: with nexa-remind stuck or
 * gone the lock screen is as it was. */
#ifndef NEXA_LOCKER_DESK_H
#define NEXA_LOCKER_DESK_H

#include <errno.h>
#include <stdio.h>
#include <stdlib.h>
#include <string.h>
#include <sys/socket.h>
#include <sys/un.h>
#include <time.h>
#include <unistd.h>

#include "json.h"
#include "waiting.h"

enum { CALL_NONE, CALL_IN, CALL_OUT, CALL_ON };
enum { RING_NONE, RING_ALARM, RING_TIMER };

struct desk {
    int call, ring, say;
    char name[96], number[48], label[120], note[160];
    time_t from;            /* when the call was answered */
    double note_at;
    char ask[48];           /* waits for the socket: nexa-remind is starting */
    double ask_at;
    int fd;
    size_t got;
    char buf[2048];
};

static inline void desk_close(struct desk *d)
{
    if (d->fd >= 0) close(d->fd);
    d->fd = -1;
    d->got = 0;
    d->call = d->ring = 0;
}

/* 1 when the line went out. */
static inline int desk_send(struct desk *d, const char *cmd)
{
    char line[64];
    int n = snprintf(line, sizeof line, "%s\n", cmd);
    if (d->fd < 0 || n < 0 || n >= (int)sizeof line) return 0;
    return send(d->fd, line, (size_t)n, MSG_NOSIGNAL | MSG_DONTWAIT) == n;
}

/* Tried once a second while there is no connection. */
static inline void desk_connect(struct desk *d, double now)
{
    if (d->fd < 0) {
        struct sockaddr_un a = {.sun_family = AF_UNIX};
        const char *run = getenv("XDG_RUNTIME_DIR");
        int len = snprintf(a.sun_path, sizeof a.sun_path, "%s/nexa-ring.sock", run ? run : "/nonexistent");
        if (len < 0 || (size_t)len >= sizeof a.sun_path) return;
        int fd = socket(AF_UNIX, SOCK_STREAM | SOCK_CLOEXEC | SOCK_NONBLOCK, 0);
        if (fd < 0) return;
        if (connect(fd, (struct sockaddr *)&a, sizeof a) < 0) {
            close(fd);
            return;
        }
        d->fd = fd;
        d->got = 0;
    }
    if (d->ask[0]) {
        if (now - d->ask_at < 30) desk_send(d, d->ask);  /* later nobody expects it */
        d->ask[0] = 0;
    }
}

static inline void desk_apply(struct desk *d, char *line, double now)
{
    struct jdoc j = {0};
    if (json_parse(&j, line) == 0 && j.count > 0 && j.n[0].type == J_OBJ) {
        int say = (int)json_num(&j, 0, "say", 0);
        d->call = (int)json_num(&j, 0, "call", 0);
        d->ring = (int)json_num(&j, 0, "ring", 0);
        d->from = (time_t)json_num(&j, 0, "from", 0);
        waiting_copy(d->name, sizeof d->name, json_str(&j, 0, "name", ""));
        waiting_copy(d->number, sizeof d->number, json_str(&j, 0, "number", ""));
        waiting_copy(d->label, sizeof d->label, json_str(&j, 0, "label", ""));
        waiting_copy(d->note, sizeof d->note, json_str(&j, 0, "note", ""));
        /* what was said before this lock screen came isn't news */
        if (say != d->say) d->note_at = d->say >= 0 ? now : -100;
        d->say = say;
    }
    json_free(&j);
}

/* d->fd is readable. 1 if something was said (or it is gone). */
static inline int desk_read(struct desk *d, double now)
{
    ssize_t r = read(d->fd, d->buf + d->got, sizeof d->buf - 1 - d->got);
    if (r < 0 && (errno == EAGAIN || errno == EINTR)) return 0;
    if (r <= 0) {
        desk_close(d);
        d->say = -1;
        return 1;
    }
    d->got += (size_t)r;
    d->buf[d->got] = 0;
    int any = 0;
    char *nl;
    while ((nl = strchr(d->buf, '\n'))) {
        *nl = 0;
        desk_apply(d, d->buf, now);
        d->got -= (size_t)(nl + 1 - d->buf);
        memmove(d->buf, nl + 1, d->got + 1);
        any = 1;
    }
    if (d->got >= sizeof d->buf - 1) desk_close(d);
    return any;
}

#endif
