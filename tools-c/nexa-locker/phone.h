/* The lock screen on a phone (NEXA_PHONE=1, set by nexa-desktop): included
 * by nexa-locker.c, and nothing like its PC layout. The home's sky, its
 * lights drifting slowly; the date over the time; what arrived, as glass
 * cards by the thumb. Drag up to open. An
 * account with a password gets a pad there: hexagon keys as on the Phone, or
 * letters. The locker draws the pad itself, since nothing else may show
 * above a locked screen. For the same reason calls and alarms are shown,
 * answered and stopped here (desk.h), and emergency numbers called. */

enum { K_CHAR, K_DEL, K_OK, K_LETTERS, K_DIGITS, K_SHIFT, K_SYMBOLS, K_SPACE, K_SOS, K_DIAL, K_SOS_BACK, K_SOS_DEL, K_SOS_CALL };
struct key { double x, y, w, h; int kind, round; char label[12]; };

static struct {
    nexa_spring lift;              /* 0 the clock, 1 the pad (or opening) */
    double at;                     /* the spring's last step */
    int down, moved, key;          /* the finger; the key under it */
    double x0, y0, from, y, vy, t;
    int page;                      /* 0 digits, 1 letters, 2 capitals, 3 symbols, 4 emergency call */
    char dial[16];                 /* the emergency number */
    struct { struct rect r; const char *cmd; } act[2];  /* answer, end, stop, snooze */
    int nact, hit;                 /* hit: the one under the finger, or -1 */
    struct key keys[48];
    int nkeys;
    struct rect power;
    double W, H;
    double core_at;                /* when the mark began to draw itself; 0: not yet */
    int booting;                   /* 1: the boot animation's end is played; 2: its last picture is due */
    double boot_t;                 /* seconds into it */
    /* the sky */
    double sky_t, drift;           /* how far along its lights are; 0 at rest .. 1 drifting */
    double sky_at, cost;           /* when it last moved; what a frame costs */
} P = {.key = -1, .hit = -1};

#define BOOT_S 1.8   /* the end of the boot animation (phone_boot) */

static void phone_init(void) {
    nexa_spring_init(&P.lift, NEXA_SPRING_SNAPPY, 0);
    P.at = now_s();
    P.booting = A.boot && !A.preview && !reduce_motion();
}
/* No waiting for the animation to end. */
static void phone_boot_over(void) { if (P.booting == 1) P.booting = 2; }

/* A real keyboard's key: the pad comes up. */
static void phone_type(void) {
    phone_boot_over();
    if (P.page == 4) P.page = 0;
    if (!A.live) P.lift.target = 1;
}

static void phone_cancel(void) {
    P.down = 0;
    P.key = P.hit = -1;
    P.lift.target = P.lift.value > 0.5;
    A.redraw = 1;
}

/* The phone has just started: the end of the boot animation (bootsplash-
 * phone.h) is played here, since the desktop has the screen by then. The ring
 * closes, the comb fades, the Core goes up to its place over the date, and
 * the time appears. Seconds into it; BOOT_S: over. */
static double phone_boot(void) {
    return P.booting == 1 ? fmin(P.boot_t, BOOT_S) : BOOT_S;
}
static double boot_part(double from, double to) { return smooth(clampd((phone_boot() - from) / (to - from), 0, 1)); }

/* The Nexa Core over the date draws itself as the phone locks. */
#define CORE_S 1.1
static double core_drawn(void) {
    if (A.preview || A.boot || reduce_motion()) return 1;
    if (!P.core_at) P.core_at = now_s();
    return clampd((now_s() - P.core_at) / CORE_S, 0, 1);
}

static int phone_moving(void) {
    if (P.booting) return 1;
    if (P.core_at && now_s() - P.core_at < CORE_S + 0.1) return 1;
    return P.down || fabs(P.lift.value - P.lift.target) > 0.002 || fabs(P.lift.velocity) > 0.01;
}

/* ---------- the sky ---------- */

#define SKY_FPS 15.0   /* its lights are soft and slow: more can't be seen */

static cairo_surface_t *phone_sky(int BW, int BH) {
    double risen = SCENE_RISEN + (1 - SCENE_RISEN) * boot_part(0.2, 1.1);
    if (risen < 1) {  /* still coming up */
        int w = BW / 8 > 0 ? BW / 8 : 1, h = BH / 8 > 0 ? BH / 8 : 1, kind = nexa_sky_now();
        cairo_surface_t *out = cairo_image_surface_create(CAIRO_FORMAT_RGB24, w, h);
        unsigned char *px = cairo_image_surface_get_data(out);
        for (int y = 0; px && y < h; y++)
            for (int x = 0; x < w; x++) {
                float v[3];
                scene_sky(kind, (float)risen, (x + 0.5f) / w, (y + 0.5f) / h, (float)h / w, v);
                ((uint32_t *)(px + y * cairo_image_surface_get_stride(out)))[x] =
                    (uint32_t)(clampd(v[0], 0, 1) * 255) << 16 | (uint32_t)(clampd(v[1], 0, 1) * 255) << 8 | (uint32_t)(clampd(v[2], 0, 1) * 255);
            }
        cairo_surface_mark_dirty(out);
        return out;
    }
    /* They go back to their places as the phone opens: the home's rest there. */
    double gone = A.unlock_at > 0 ? smooth((now_s() - (A.unlock_at - UNLOCK_S)) / UNLOCK_S) : 0;
    return nexa_sky(nexa_sky_now(), BW / 8 > 0 ? BW / 8 : 1, BH / 8 > 0 ? BH / 8 : 1, P.sky_t, smooth(P.drift) * (1 - gone));
}

/* Not with Reduce motion, nor on the last of the battery. */
static int phone_sky_moves(void) {
    if (A.preview || !A.locked || A.tr != TR_NONE || P.booting || reduce_motion()) return 0;
    return !(A.tm.bat >= 0 && A.tm.bat <= 20 && strcmp(A.tm.bat_state, "Charging") && strcmp(A.tm.bat_state, "Full"));
}

/* Seconds until it should be drawn again; -1: it rests, or the screen is off. */
static double phone_sky_in(void) {
    struct output *o;
    int seen = 0;
    if (!phone_sky_moves()) return -1;
    wl_list_for_each(o, &A.outputs, link) seen |= o->configured && !o->shown;
    if (!seen) return -1;
    /* A slow phone (or QEMU) keeps most of its time for the finger. */
    double every = fmax(1 / SKY_FPS, 3 * P.cost);
    return clampd(P.sky_at + every - now_s(), 0, 1);
}

static void phone_drew(double took) { P.cost = P.cost > 0 ? 0.8 * P.cost + 0.2 * took : took; }

/* Called once a frame, before it is drawn. */
static void phone_sky_step(void) {
    double t = now_s(), dt = clampd(t - P.sky_at, 0, 1);
    P.sky_at = t;
    if (!phone_sky_moves()) return;
    P.sky_t += dt;
    P.drift = clampd(P.drift + dt / 4, 0, 1);
}
static int phone_sky_moved(void) { return P.drift > 0 || P.booting; }

static void phone_step(void) {
    double t = now_s();
    /* On a slow phone it takes longer, rather than jumping to the end. */
    if (P.booting == 2) P.booting = 0;
    else if (P.booting && A.locked && (P.boot_t += fmin(t - P.at, 0.15)) >= BOOT_S) P.booting = 2;
    phone_sky_step();
    if (!P.down || !P.moved) {
        if (reduce_motion()) nexa_spring_snap(&P.lift);
        else nexa_spring_step(&P.lift, clampd(t - P.at, 0, 0.05));
    }
    P.at = t;
}

static void add_key(double x, double y, double w, double h, int round, int kind, const char *label) {
    if (P.nkeys == 48) return;
    struct key *k = &P.keys[P.nkeys++];
    *k = (struct key){.x = x, .y = y, .w = w, .h = h, .round = round, .kind = kind};
    snprintf(k->label, sizeof k->label, "%s", label);
}

/* Where the keys are with the pad up. */
static void phone_keys(double W, double H) {
    double U = W / 360;
    P.nkeys = 0;
    if (P.page == 0) {
        /* 1 2 3 / 4 5 6 / 7 8 9 / abc 0 Delete: the Phone's keypad. */
        double r = 36 * U, across = 98 * U, down = 82 * U, top = H - 360 * U;
        static const char *const pad[12] = {"1", "2", "3", "4", "5", "6", "7", "8", "9", "abc", "0", "Delete"};
        for (int i = 0; i < 12; i++)
            add_key(W / 2 + (i % 3 - 1) * across, top + i / 3 * down, r, 0, 1, i == 9 ? K_LETTERS : i == 11 ? K_DEL : K_CHAR, pad[i]);
        if (A.disk) {
            add_key(W / 2 - 78 * U, H - 62 * U, 156 * U, 44 * U, 0, K_OK, "Open");
            return;
        }
        add_key(W / 2 - 134 * U, H - 62 * U, 104 * U, 44 * U, 0, K_SOS, "Emergency");
        add_key(W / 2 - 22 * U, H - 62 * U, 156 * U, 44 * U, 0, K_OK, "Open");
        return;
    }
    if (P.page == 4) {
        double r = 36 * U, across = 98 * U, down = 82 * U, top = H - 360 * U;
        static const char *const pad[12] = {"1", "2", "3", "4", "5", "6", "7", "8", "9", "*", "0", "#"};
        for (int i = 0; i < 12; i++)
            add_key(W / 2 + (i % 3 - 1) * across, top + i / 3 * down, r, 0, 1, K_DIAL, pad[i]);
        add_key(W / 2 - 134 * U, H - 62 * U, 84 * U, 44 * U, 0, K_SOS_BACK, "Cancel");
        add_key(W / 2 - 42 * U, H - 62 * U, 84 * U, 44 * U, 0, K_SOS_CALL, "Call");
        add_key(W / 2 + 50 * U, H - 62 * U, 84 * U, 44 * U, 0, K_SOS_DEL, "Delete");
        return;
    }
    if (!A.disk) add_key(W - 104 * U, 28 * U, 92 * U, 32 * U, 0, K_SOS, "Emergency");
    static const char *const rows[3][4] = {{"1234567890", "qwertyuiop", "asdfghjkl", "zxcvbnm"},
                                           {"1234567890", "QWERTYUIOP", "ASDFGHJKL", "ZXCVBNM"},
                                           {"!\"#$%&'()*", "+,-./:;<=>", "?@[\\]^_`{", "|}~"}};
    double kw = (W - 12 * U) / 10, kh = 50 * U, top = H - 66 * U - 4 * kh;
    for (int r = 0; r < 4; r++) {
        const char *s = rows[P.page - 1][r];
        int n = (int)strlen(s);
        double x = W / 2 - n * kw / 2;
        for (int i = 0; i < n; i++) {
            char l[2] = {s[i], 0};
            add_key(x + i * kw + 2 * U, top + r * kh + 3 * U, kw - 4 * U, kh - 6 * U, 0, K_CHAR, l);
        }
        if (r == 3) {
            double w = 1.5 * kw - 4 * U;
            if (P.page != 3) add_key(6 * U + 2 * U, top + r * kh + 3 * U, w, kh - 6 * U, 0, K_SHIFT, "Shift");
            add_key(W - 6 * U - w - 2 * U, top + r * kh + 3 * U, w, kh - 6 * U, 0, K_DEL, "Del");
        }
    }
    double y = H - 62 * U;
    add_key(8 * U, y, 56 * U, 44 * U, 0, K_DIGITS, "123");
    add_key(68 * U, y, 56 * U, 44 * U, 0, K_SYMBOLS, P.page == 3 ? "abc" : "#+=");
    add_key(128 * U, y, 128 * U, 44 * U, 0, K_SPACE, "space");
    add_key(W - 100 * U, y, 92 * U, 44 * U, 0, K_OK, "Open");
}

static int phone_key_at(double x, double y) {
    phone_keys(P.W, P.H);
    for (int i = 0; i < P.nkeys; i++) {
        const struct key *k = &P.keys[i];
        if (k->round ? hypot(x - k->x, y - k->y) <= k->w + 4 : x >= k->x - 2 && x < k->x + k->w + 2 && y >= k->y - 3 && y < k->y + k->h + 3) return i;
    }
    return -1;
}

static const rgb P_WHITE = {1, 1, 1}, P_INK = {0.09, 0.06, 0.16}, P_CORAL = {0.93, 0.27, 0.48}, P_GREEN = {0.27, 0.84, 0.55};

static void dot(cairo_t *cr, double x, double y, double r) {
    cairo_new_path(cr);
    cairo_arc(cr, x, y, r, 0, 2 * M_PI);
}

/* What arrived, stacked up from y (its lower end). */
static void phone_cards(cairo_t *cr, double W, double y, double U, double alpha) {
    const struct waiting *w = &A.waiting;
    int n = w->n < 3 ? w->n : 3;
    if (w->apps > 3) {
        char more[48];
        snprintf(more, sizeof more, "and %d more app%s", w->apps - 3, w->apps == 4 ? "" : "s");
        text(cr, "Inter Medium", 13 * U, 0, more, W / 2, y - 8 * U, 1, P_WHITE, 0.8 * alpha);
        y -= 28 * U;
    }
    for (int i = 0; i < n; i++) y -= (w->app[i].summary[0] ? 66 : 50) * U;
    for (int i = 0; i < n; i++) {
        const struct waiting_app *a = &w->app[i];
        double h = (a->summary[0] ? 58 : 42) * U, slide = (1 - smooth((now_s() - a->shown_at) / 0.35)) * 24 * U;
        char head[96];
        rounded_rect(cr, 14 * U, y + slide, W - 28 * U, h, 20 * U);
        nexa_pane(cr, y + slide, h, U, 0.2, alpha);
        dot(cr, 34 * U, y + slide + (a->summary[0] ? 19 * U : h / 2), 4.5 * U);
        set_rgb(cr, a->critical ? P_CORAL : P_WHITE, 0.95 * alpha);
        cairo_fill(cr);
        if (a->count > 1) snprintf(head, sizeof head, "%s  \xc2\xb7  %d", a->app, a->count);
        else snprintf(head, sizeof head, "%s", a->app);
        text_fit(cr, "Inter Semi-Bold", 14 * U, head, 46 * U, y + slide + (a->summary[0] ? 19 * U : h / 2), W - 78 * U, P_WHITE, alpha);
        if (a->summary[0]) text_fit(cr, "Inter", 13.5 * U, a->summary, 30 * U, y + slide + 39 * U, W - 62 * U, P_WHITE, 0.9 * alpha);
        y += h + 8 * U;
    }
}

/* The Phone's own icons (assets/iconset), as one line: call and hang up. */
static void draw_handset(cairo_t *cr, int end, double cx, double cy, double s, rgb c, double a) {
    static const float call[][2] = {{5.2f, 3.2f}, {8.6f, 3.2f}, {10.1f, 7.9f}, {7.9f, 9.7f}, {10.6f, 13.6f}, {14.3f, 16.1f}, {16.1f, 13.9f},
                                    {20.8f, 15.4f}, {20.8f, 18.8f}, {18.55f, 20.8f}, {11.6f, 18.6f}, {5.4f, 12.4f}, {3.2f, 5.4f}},
                       stop[][2] = {{23, 13.7f}, {20.6f, 16.1f}, {16.2f, 13.9f}, {16.5f, 11}, {11.9f, 10.2f}, {7.5f, 11}, {7.8f, 13.9f},
                                    {3.4f, 16.1f}, {1, 13.7f}, {1.1f, 10.8f}, {7.6f, 7.4f}, {16.4f, 7.4f}, {22.9f, 10.8f}};
    cairo_new_path(cr);
    for (int i = 0; i < 13; i++) {
        const float *p = end ? stop[i] : call[i];
        cairo_line_to(cr, cx + (p[0] - 12) * s / 24, cy + (p[1] - 12) * s / 24);
    }
    cairo_close_path(cr);
    cairo_set_line_join(cr, CAIRO_LINE_JOIN_ROUND);
    cairo_set_line_width(cr, 2 * s / 24);
    set_rgb(cr, c, a);
    cairo_stroke(cr);
}

/* One line in the middle, as large as it fits. */
static void text_mid(cairo_t *cr, const char *font, double px, const char *s, double W, double y, double room, double a) {
    double w = text(cr, font, px, 0, s, 0, y, 0, P_WHITE, 0);  /* only to measure it */
    if (w > room && room / w >= 0.6) px *= room / w * 0.99, w = room;
    if (w > room) text_fit(cr, font, px * 0.6, s, (W - room) / 2, y, room, P_WHITE, a);
    else text(cr, font, px, 0, s, W / 2, y, 1, P_WHITE, a);
}

static void phone_act(double x, double y, double w, double h, const char *cmd) {
    P.act[P.nact].r = (struct rect){x, y, w, h};
    P.act[P.nact++].cmd = cmd;
}

/* A hexagon to tap, its word under it. */
static void draw_call_key(cairo_t *cr, double x, double y, double U, const char *cmd, const char *word, int end, double a) {
    int hot = P.down && P.hit == P.nact;
    phone_act(x - 44 * U, y - 42 * U, 88 * U, 100 * U, cmd);
    nexa_hexagon(cr, x, y, (hot ? 34 : 38) * U);
    set_rgb(cr, end ? P_CORAL : P_GREEN, a);
    cairo_fill(cr);
    draw_handset(cr, end, x, y, 32 * U, end ? P_WHITE : (rgb){0.03, 0.19, 0.11}, a);
    text(cr, "Inter Medium", 13 * U, 0, word, x, y + 52 * U, 1, P_WHITE, 0.95 * a);
}

/* A call, in place of the time. */
static void draw_phone_call(cairo_t *cr, double W, double H, double y, double U, double a) {
    const struct desk *d = &A.desk;
    char buf[64];
    if (d->number[0]) draw_avatar(cr, d->name, d->name, W / 2, y + 170 * U, 50 * U, a);
    else {
        nexa_hexagon(cr, W / 2, y + 170 * U, 50 * U);
        nexa_pane(cr, y + 120 * U, 100 * U, U, 0.2, a);
        draw_handset(cr, 0, W / 2, y + 170 * U, 40 * U, P_WHITE, a);
    }
    text_mid(cr, "Inter Display Semi-Bold", 32 * U, d->name, W, y + 258 * U, W - 40 * U, a);
    if (d->number[0]) text(cr, "Inter Medium", 16 * U, 0, d->number, W / 2, y + 290 * U, 1, P_WHITE, 0.85 * a);
    long s = d->from ? (long)(time(NULL) - d->from) : 0;
    if (s < 0) s = 0;
    if (d->call == CALL_IN) snprintf(buf, sizeof buf, "is calling you");
    else if (d->call == CALL_OUT) snprintf(buf, sizeof buf, "Calling...");
    else if (s >= 3600) snprintf(buf, sizeof buf, "%ld:%02ld:%02ld", s / 3600, s / 60 % 60, s % 60);
    else snprintf(buf, sizeof buf, "%ld:%02ld", s / 60, s % 60);
    text(cr, "Inter Medium", 17 * U, 0, buf, W / 2, y + (d->number[0] ? 318 : 292) * U, 1, P_WHITE, 0.95 * a);
    double by = H - 158 * U + y;
    if (d->call == CALL_IN) {
        draw_call_key(cr, W / 2 - 88 * U, by, U, "end", "Decline", 1, a);
        draw_call_key(cr, W / 2 + 88 * U, by, U, "answer", "Answer", 0, a);
    } else draw_call_key(cr, W / 2, by, U, "end", "Hang up", 1, a);
}

/* An alarm or the timer, under the time. */
static void draw_phone_ring(cairo_t *cr, double W, double H, double y, double U, double a) {
    const struct desk *d = &A.desk;
    int alarm = d->ring == RING_ALARM;
    text(cr, "Inter Display Semi-Bold", 28 * U, 0, alarm ? "Alarm" : "Time's up", W / 2, y + 250 * U, 1, P_WHITE, a);
    if (d->label[0]) text_mid(cr, "Inter Medium", 18 * U, d->label, W, y + 284 * U, W - 40 * U, 0.95 * a);
    double x = W / 2 - 134 * U, w = 268 * U, by = H - (alarm ? 226 : 162) * U + y;
    rounded_rect(cr, x, by, w, 60 * U, 30 * U);
    set_rgb(cr, P_CORAL, (P.down && P.hit == P.nact ? 0.8 : 1) * a);
    cairo_fill(cr);
    phone_act(x, by, w, 60 * U, "stop");
    text(cr, "Inter Semi-Bold", 19 * U, 0, "Stop", W / 2, by + 30 * U, 1, P_WHITE, a);
    if (!alarm) return;
    by += 72 * U;
    rounded_rect(cr, x, by, w, 52 * U, 26 * U);
    nexa_pane(cr, by, 52 * U, U, P.down && P.hit == P.nact ? 0.4 : 0.2, a);
    phone_act(x, by, w, 52 * U, "snooze");
    text(cr, "Inter Medium", 16 * U, 0, "9 more minutes", W / 2, by + 26 * U, 1, P_WHITE, a);
}

/* nexa-remind said something: a call or an alarm comes to the front, also
 * over a half typed PIN. */
static void phone_heard(int call, int ring) {
    if ((A.desk.call && !call) || (A.desk.ring && !ring)) {
        phone_boot_over();
        phone_cancel();
        wipe_password();
        P.lift.target = 0;
        P.lift.velocity = 0;
        P.page = 0;
        P.dial[0] = 0;
    } else if (A.desk.call != call || A.desk.ring != ring) P.hit = -1;  /* the button under the finger is another now */
    A.redraw = 1;
}

/* An emergency number, without the PIN: nexa-remind checks it and calls. It
 * may not be there yet just after a start. */
static void phone_sos(void) {
    struct desk *d = &A.desk;
    if (!P.dial[0]) return;
    snprintf(d->ask, sizeof d->ask, "sos %s", P.dial);
    d->ask_at = now_s();
    if (d->fd >= 0) {
        if (!desk_send(d, d->ask)) snprintf(d->note, sizeof d->note, "The phone isn't answering. Try again.");
        else snprintf(d->note, sizeof d->note, "Calling %s", P.dial);
        d->note_at = now_s();
        d->ask[0] = 0;
        return;
    }
    snprintf(d->note, sizeof d->note, "Calling %s", P.dial);
    d->note_at = now_s();
    if (fork() == 0) {
        sigset_t none;
        sigemptyset(&none);
        sigprocmask(SIG_SETMASK, &none, NULL);
        signal(SIGPIPE, SIG_DFL);
        signal(SIGINT, SIG_DFL);
        signal(SIGHUP, SIG_DFL);
        setsid();
        execlp("nexa-remind", "nexa-remind", (char *)NULL);
        _exit(127);
    }
}

/* The comb and the Core on their way from the boot animation. */
static void draw_phone_boot(cairo_t *cr, double W, double H, double U) {
    double go = boot_part(0.3, 1.3), fade = 1 - boot_part(0.25, 0.95), su = scene_unit((float)W, (float)H);
    double y = SCENE_CORE_Y * H + (SCENE_LOCK_Y * U - SCENE_CORE_Y * H) * go, r = SCENE_CORE_R * su + (SCENE_LOCK_R * U - SCENE_CORE_R * su) * go;
    if (fade > 0) {
        struct scene_tile tile[SCENE_TILES];
        double grow = su * (1 + 0.15 * (1 - fade)), cy = SCENE_CORE_Y * H + 0.4 * (y - SCENE_CORE_Y * H);
        int kind = nexa_sky_now();
        for (int i = 0, n = scene_comb(tile); i < n; i++) {
            unsigned c = scene_tint[kind][tile[i].tint];
            nexa_core_path(cr, W / 2 + tile[i].x * grow, cy + tile[i].y * grow, SCENE_TILE_R * grow);
            cairo_set_source_rgba(cr, (c >> 16) / 255.0, (c >> 8 & 255) / 255.0, (c & 255) / 255.0, SCENE_FILL * tile[i].light * fade);
            cairo_fill_preserve(cr);
            cairo_set_source_rgba(cr, 1, 1, 1, SCENE_EDGE * tile[i].light * fade);
            cairo_set_line_width(cr, su);
            cairo_stroke(cr);
        }
    }
    cairo_save(cr);
    cairo_set_line_cap(cr, CAIRO_LINE_CAP_ROUND);
    cairo_set_source_rgba(cr, 1, 1, 1, 1);
    nexa_core_path(cr, W / 2, y, r);
    cairo_set_line_width(cr, CORE_LINE * r);
    cairo_stroke(cr);
    nexa_core_ring(cr, W / 2, y, r, -M_PI / 2, 0.9 + 0.1 * boot_part(0, 0.35), 1);
    cairo_new_path(cr);
    cairo_arc(cr, W / 2, y, CORE_DOT * r, 0, 2 * M_PI);
    cairo_fill(cr);
    cairo_restore(cr);
}

static void draw_phone(cairo_t *cr, struct output *o, double W, double H) {
    double U = W / 360, t = now_s();
    char buf[192], hh[4], mm[4];
    P.W = W;
    P.H = H;
    double lift = P.lift.value, gone = 0;
    if (A.unlock_at > 0) gone = reduce_motion() ? 0 : clampd(nexa_spring_curve(t - (A.unlock_at - UNLOCK_S), NEXA_SPRING_SMOOTH, 0), 0, 1);
    double up = clampd(lift, -0.1, 1.1), a = clampd(1 - 1.6 * up, 0, 1) * (1 - gone);
    double shake = t - A.wrong_at < 0.6 ? sin((t - A.wrong_at) * 46) * exp(-(t - A.wrong_at) * 6) * 12 * U : 0;

    double begun = boot_part(1.1, BOOT_S);  /* the time comes when the Core is up */
    if (begun < 1) {
        draw_phone_boot(cr, W, H, U);
        a *= begun;
        if (a <= 0) return;
    }

    /* The status line. */
    if (A.tm.bat >= 0) {
        snprintf(buf, sizeof buf, "%s%d%%", !strcmp(A.tm.bat_state, "Charging") ? "+" : "", A.tm.bat);
        text(cr, "Inter Semi-Bold", 12 * U, 0, buf, W - 20 * U, 14 * U, 2, P_WHITE, 0.95 * begun);
    }

    time_t wall = time(NULL);
    struct tm tmv;
    localtime_r(&wall, &tmv);
    nexa_clock(&tmv, hh, mm);
    /* The date over the time. */
    double y = -(up * 120 + gone * 260) * U;
    P.nact = 0;
    if (a > 0 && A.desk.call) draw_phone_call(cr, W, H, y, U, a);
    else if (a > 0) {
        if (begun >= 1) nexa_core(cr, W / 2, y + SCENE_LOCK_Y * U, (SCENE_LOCK_R + 10 * gone) * U, core_drawn(), -1, a);
        strftime(buf, sizeof buf, "%A, %e %B", &tmv);
        for (char *q = buf; *q; q++) if (q[0] == ' ' && q[1] == ' ') memmove(q, q + 1, strlen(q));
        text(cr, "Inter Display Semi-Bold", 20 * U, 0, buf, W / 2, y + 74 * U, 1, P_WHITE, 0.95 * a);
        snprintf(buf, sizeof buf, "%s:%s", hh, mm);
        text(cr, "Inter Display Semi-Bold", 106 * U, 0, buf, W / 2, y + 138 * U, 1, P_WHITE, a);
        if (A.desk.ring) draw_phone_ring(cr, W, H, y, U, a);
        else phone_cards(cr, W, H - 108 * U + y, U, a);
    }
    if (a > 0) {
        /* The bar the finger lifts. */
        double by = H - 13 * U - up * 160 * U, bw = (134 + 20 * up) * U;
        rounded_rect(cr, W / 2 - bw / 2, by, bw, 5 * U, 2.5 * U);
        set_rgb(cr, P_WHITE, 0.95 * a);
        cairo_fill(cr);
        text(cr, "Inter Medium", 14 * U, 0, "Slide up to open", W / 2, H - 34 * U, 1, P_WHITE, 0.9 * a);
    }
    P.power = (struct rect){0};
    if (a > 0 && !A.desk.call && !A.desk.ring) {
        /* Turning the phone off never needs the password. */
        int armed = A.armed == P_OFF && t - A.armed_at < 4;
        double qx = W - 44 * U, qy = H - 62 * U;
        P.power = (struct rect){qx - 28 * U, qy - 28 * U, 56 * U, 56 * U};
        nexa_hexagon(cr, qx, qy, 24 * U);
        if (armed) {
            set_rgb(cr, P_CORAL, a);
            cairo_fill(cr);
        } else nexa_pane(cr, qy - 24 * U, 48 * U, U, 0.2, a);
        draw_power_icon(cr, P_OFF, qx, qy, 17 * U, P_WHITE, a);
        if (armed) text(cr, "Inter Medium", 12 * U, 0, "Tap again", qx, qy + 37 * U, 1, P_WHITE, a);
    }

    /* The pad. */
    double pa = clampd((up - 0.35) * 1.8, 0, 1) * (1 - gone);
    if (pa <= 0 || A.live) return;
    set_rgb(cr, P_INK, 0.28 * pa);  /* the sky steps back */
    cairo_paint(cr);
    int sos = P.page == 4;
    double off = (1 - up) * 90 * U - gone * 60 * U, top = P.page && !sos ? H - 420 * U : H - 540 * U;
    cairo_save(cr);
    cairo_translate(cr, 0, off);
    snprintf(buf, sizeof buf, "%s:%s", hh, mm);
    text(cr, "Inter Semi-Bold", 14 * U, 0, buf, W / 2, 40 * U - off, 1, P_WHITE, pa);
    nexa_core(cr, W / 2, top - 46 * U, 17 * U, 1, A.checking && !reduce_motion() ? t * 5 : -1, pa);
    text(cr, "Inter Display Semi-Bold", 24 * U, 0, sos ? "Emergency call" : A.display_name, W / 2, top, 1, P_WHITE, pa);
    rgb sc = P_WHITE;
    if (sos) snprintf(buf, sizeof buf, "%s", t - A.desk.note_at < 8 ? A.desk.note : "112 works in most countries");
    else if (A.unlock_at > 0) snprintf(buf, sizeof buf, "Open");
    else if (A.checking) snprintf(buf, sizeof buf, "Checking...");
    else if (A.cooldown_until > t) snprintf(buf, sizeof buf, "Too many tries. Wait %d s", (int)ceil(A.cooldown_until - t));
    else if (t - A.wrong_at < 4) snprintf(buf, sizeof buf, "That's not it. Try again");
    else snprintf(buf, sizeof buf, P.page ? "Enter your password" : A.disk ? "Enter your PIN to open it, or tap abc" : "Enter your PIN, or tap abc");
    if (sos) text_mid(cr, "Inter Medium", 14 * U, buf, W, top + 30 * U, W - 32 * U, 0.92 * pa);
    else text(cr, "Inter Medium", 14 * U, 0, buf, W / 2, top + 30 * U, 1, sc, 0.92 * pa);
    int shown = A.pw_chars > 14 ? 14 : A.pw_chars;
    double dots = top + 66 * U, st = 22 * U;
    if (sos) text(cr, "Inter Display Semi-Bold", 34 * U, 0, P.dial, W / 2, dots + 6 * U, 1, P_WHITE, pa);
    else if (A.checking) {
        for (int i = 0; i < 3; i++) {
            double ph = 0.5 + 0.5 * sin(t * 7 - i * 0.9);
            dot(cr, W / 2 + (i - 1) * 24 * U, dots, (5 + 2 * ph) * U);
            set_rgb(cr, P_WHITE, (0.4 + 0.6 * ph) * pa);
            cairo_fill(cr);
        }
    } else if (!shown) {
        rounded_rect(cr, W / 2 - 60 * U + shake, dots - 1.5 * U, 120 * U, 3 * U, 1.5 * U);
        set_rgb(cr, t - A.wrong_at < 1.2 ? P_CORAL : P_WHITE, 0.6 * pa);
        cairo_fill(cr);
    } else for (int i = 0; i < shown; i++) {
        double r = 6 * U;
        if (i == shown - 1 && t - A.typed_at < 0.2) r *= 1 + 0.5 * (1 - (t - A.typed_at) / 0.2);
        dot(cr, W / 2 + shake + (i - (shown - 1) / 2.0) * st, dots, r);
        set_rgb(cr, P_WHITE, pa);
        cairo_fill(cr);
    }
    phone_keys(W, H);
    for (int i = 0; i < P.nkeys; i++) {
        const struct key *k = &P.keys[i];
        int hot = P.down && P.key == i, digit = k->kind == K_CHAR || k->kind == K_DIAL, main_ = k->kind == K_OK || k->kind == K_SOS_CALL, on = k->kind == K_SHIFT && P.page == 2;
        double kx = k->round ? k->x : k->x + k->w / 2, ky = k->round ? k->y : k->y + k->h / 2;
        if (k->round) nexa_hexagon(cr, kx, ky, k->w * (hot ? 0.92 : 0.98));
        else rounded_rect(cr, k->x, k->y, k->w, k->h, k->kind == K_CHAR ? 9 * U : 14 * U);
        if (main_ && (sos ? P.dial[0] != 0 : A.pw_len > 0)) set_rgb(cr, sos ? P_GREEN : P_CORAL, (hot ? 0.8 : 1) * pa);  /* something to open with */
        else if (on || (hot && !main_)) set_rgb(cr, P_WHITE, (on ? 0.9 : 0.5) * pa);
        else set_rgb(cr, P_WHITE, (digit ? 0.2 : k->round ? 0 : 0.14) * pa);
        cairo_fill(cr);
        double size = k->round && digit ? 32 * U : k->kind == K_CHAR ? 20 * U : k->w < 60 * U ? 12 * U : 14 * U;
        static const char *const under[10] = {"", "", "A B C", "D E F", "G H I", "J K L", "M N O", "P Q R S", "T U V", "W X Y Z"};
        const char *sub = k->round && k->label[0] >= '0' && k->label[0] <= '9' ? under[k->label[0] - '0'] : "";
        text(cr, k->round && digit ? "Inter Display Medium" : "Inter Medium", size, 0, k->label, kx, ky - (*sub ? 6 * U : 0), 1,
             on || (k->kind == K_SOS_CALL && P.dial[0]) ? P_INK : P_WHITE, pa);
        if (*sub) text(cr, "Inter Semi-Bold", 9 * U, 0, sub, kx, ky + 16 * U, 1, P_WHITE, 0.85 * pa);
    }
    cairo_restore(cr);
}

/* ---------- the finger ---------- */

static void phone_down(double x, double y) {
    if (A.tr != TR_NONE || A.unlock_at > 0 || !P.W) return;
    phone_boot_over();
    P.down = 1;
    P.moved = 0;
    P.x0 = x;
    P.y0 = P.y = y;
    P.t = now_s();
    P.vy = 0;
    P.from = P.lift.value;
    P.key = !A.live && P.lift.target > 0.5 ? phone_key_at(x, y) : -1;
    P.hit = -1;
    for (int i = 0; P.lift.target < 0.5 && i < P.nact; i++) {
        struct rect r = P.act[i].r;
        if (x >= r.x && x < r.x + r.w && y >= r.y && y < r.y + r.h) P.hit = i;
    }
    A.redraw = 1;
}

static void phone_move(double x, double y) {
    if (!P.down) return;
    double t = now_s(), U = P.W / 360;
    P.vy = 0.6 * P.vy + 0.4 * (y - P.y) / fmax(t - P.t, 0.004);
    P.y = y;
    P.t = t;
    if (!P.moved && fabs(y - P.y0) > 10 * U && P.key < 0) {
        P.moved = 1;
        P.hit = -1;
    }
    if (P.key >= 0) P.key = phone_key_at(x, y);  /* it slides from key to key */
    if (P.moved) {
        P.lift.value = clampd(P.from + (P.y0 - y) / (P.H * 0.4), -0.08, 1.05);
        P.lift.target = P.lift.value;
        P.lift.velocity = 0;
    }
    A.redraw = 1;
}

static void phone_press(const struct key *k) {
    switch (k->kind) {
    case K_CHAR: handle_key(XKB_KEY_VoidSymbol, k->label); if (P.page == 2) P.page = 1; break;
    case K_SPACE: handle_key(XKB_KEY_space, " "); break;
    case K_DEL: handle_key(XKB_KEY_BackSpace, ""); break;
    case K_OK: if (A.pw_len) submit(); break;
    case K_LETTERS: P.page = 1; break;
    case K_DIGITS: P.page = 0; break;
    case K_SHIFT: P.page = P.page == 2 ? 1 : 2; break;
    case K_SOS: wipe_password(); P.page = 4; P.dial[0] = 0; A.desk.note_at = -100; break;
    case K_DIAL: if (strlen(P.dial) < sizeof P.dial - 1) strcat(P.dial, k->label); break;
    case K_SOS_DEL: if (P.dial[0]) P.dial[strlen(P.dial) - 1] = 0; break;
    case K_SOS_BACK: P.page = 0; break;
    case K_SOS_CALL: phone_sos(); break;
    case K_SYMBOLS: P.page = P.page == 3 ? 1 : 3; break;
    }
}

static void phone_up(double x, double y) {
    if (!P.down) return;
    double U = P.W / 360;
    P.down = 0;
    A.redraw = 1;
    if (now_s() - P.t > 0.12) P.vy = 0;  /* it rested before it lifted */
    if (P.key >= 0) {
        struct key k = P.keys[P.key];
        P.key = -1;
        phone_press(&k);
        return;
    }
    if (P.hit >= 0) {
        if (P.hit < P.nact) desk_send(&A.desk, P.act[P.hit].cmd);
        P.hit = -1;
        return;
    }
    if (!P.moved) {
        struct rect r = P.power;
        if (P.lift.target < 0.5 && x >= r.x && x < r.x + r.w && y >= r.y && y < r.y + r.h) {
            if (A.armed == P_OFF && now_s() - A.armed_at < 4) {
                A.armed = -1;
                power_action(P_OFF);
            } else {
                A.armed = P_OFF;
                A.armed_at = now_s();
            }
        } else A.armed = -1;
        return;
    }
    int open = P.vy < -250 * U || (P.lift.value > 0.4 && P.vy < 250 * U);
    P.lift.velocity = clampd(-P.vy / (P.H * 0.4), -8, 8);
    P.lift.target = open;
    if (!open) { wipe_password(); P.page = 0; }
    else if (A.live) submit();  /* no password to ask for */
}
