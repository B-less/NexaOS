/* The lock screen on a phone (NEXA_PHONE=1, set by nexa-desktop): included
 * by nexa-locker.c, and nothing like its PC layout. The home's sky, its
 * lights drifting slowly; the date over the time; what arrived, as glass
 * cards by the thumb. Drag up to open. An
 * account with a password gets a pad there: hexagon keys as on the Phone, or
 * letters. The locker draws the pad itself, since nothing else may show
 * above a locked screen. */

enum { K_CHAR, K_DEL, K_OK, K_LETTERS, K_DIGITS, K_SHIFT, K_SYMBOLS, K_SPACE };
struct key { double x, y, w, h; int kind, round; char label[8]; };

static struct {
    nexa_spring lift;              /* 0 the clock, 1 the pad (or opening) */
    double at;                     /* the spring's last step */
    int down, moved, key;          /* the finger; the key under it */
    double x0, y0, from, y, vy, t;
    int page;                      /* 0 digits, 1 letters, 2 capitals, 3 symbols */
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
} P = {.key = -1};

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
    if (!A.live) P.lift.target = 1;
}

static void phone_cancel(void) {
    P.down = 0;
    P.key = -1;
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
        add_key(W / 2 - 134 * U, H - 62 * U, 268 * U, 44 * U, 0, K_OK, "Open");
        return;
    }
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

static const rgb P_WHITE = {1, 1, 1}, P_INK = {0.09, 0.06, 0.16}, P_CORAL = {0.93, 0.27, 0.48};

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
    char buf[96], hh[4], mm[4];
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
    if (a > 0) {
        if (begun >= 1) nexa_core(cr, W / 2, y + SCENE_LOCK_Y * U, (SCENE_LOCK_R + 10 * gone) * U, core_drawn(), -1, a);
        strftime(buf, sizeof buf, "%A, %e %B", &tmv);
        for (char *q = buf; *q; q++) if (q[0] == ' ' && q[1] == ' ') memmove(q, q + 1, strlen(q));
        text(cr, "Inter Display Semi-Bold", 20 * U, 0, buf, W / 2, y + 74 * U, 1, P_WHITE, 0.95 * a);
        snprintf(buf, sizeof buf, "%s:%s", hh, mm);
        text(cr, "Inter Display Semi-Bold", 106 * U, 0, buf, W / 2, y + 138 * U, 1, P_WHITE, a);
        phone_cards(cr, W, H - 108 * U + y, U, a);
        /* The bar the finger lifts. */
        double by = H - 13 * U - up * 160 * U, bw = (134 + 20 * up) * U;
        rounded_rect(cr, W / 2 - bw / 2, by, bw, 5 * U, 2.5 * U);
        set_rgb(cr, P_WHITE, 0.95 * a);
        cairo_fill(cr);
        text(cr, "Inter Medium", 14 * U, 0, "Slide up to open", W / 2, H - 34 * U, 1, P_WHITE, 0.9 * a);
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
    double off = (1 - up) * 90 * U - gone * 60 * U, top = P.page ? H - 420 * U : H - 540 * U;
    cairo_save(cr);
    cairo_translate(cr, 0, off);
    snprintf(buf, sizeof buf, "%s:%s", hh, mm);
    text(cr, "Inter Semi-Bold", 14 * U, 0, buf, W / 2, 40 * U - off, 1, P_WHITE, pa);
    nexa_core(cr, W / 2, top - 46 * U, 17 * U, 1, A.checking && !reduce_motion() ? t * 5 : -1, pa);
    text(cr, "Inter Display Semi-Bold", 24 * U, 0, A.display_name, W / 2, top, 1, P_WHITE, pa);
    rgb sc = P_WHITE;
    if (A.unlock_at > 0) snprintf(buf, sizeof buf, "Open");
    else if (A.checking) snprintf(buf, sizeof buf, "Checking...");
    else if (A.cooldown_until > t) snprintf(buf, sizeof buf, "Too many tries. Wait %d s", (int)ceil(A.cooldown_until - t));
    else if (t - A.wrong_at < 4) snprintf(buf, sizeof buf, "That's not it. Try again");
    else snprintf(buf, sizeof buf, P.page ? "Enter your password" : "Enter your PIN, or tap abc");
    text(cr, "Inter Medium", 14 * U, 0, buf, W / 2, top + 30 * U, 1, sc, 0.92 * pa);
    int shown = A.pw_chars > 14 ? 14 : A.pw_chars;
    double dots = top + 66 * U, st = 22 * U;
    if (A.checking) {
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
        int hot = P.down && P.key == i, main_ = k->kind == K_OK, on = k->kind == K_SHIFT && P.page == 2;
        double kx = k->round ? k->x : k->x + k->w / 2, ky = k->round ? k->y : k->y + k->h / 2;
        if (k->round) nexa_hexagon(cr, kx, ky, k->w * (hot ? 0.92 : 0.98));
        else rounded_rect(cr, k->x, k->y, k->w, k->h, k->kind == K_CHAR ? 9 * U : 14 * U);
        if (main_ && A.pw_len) set_rgb(cr, P_CORAL, (hot ? 0.8 : 1) * pa);  /* something to open with */
        else if (on || (hot && !main_)) set_rgb(cr, P_WHITE, (on ? 0.9 : 0.5) * pa);
        else set_rgb(cr, P_WHITE, (k->kind == K_CHAR ? 0.2 : k->round ? 0 : 0.14) * pa);
        cairo_fill(cr);
        double size = k->round && k->kind == K_CHAR ? 32 * U : k->kind == K_CHAR ? 20 * U : k->w < 60 * U ? 12 * U : 14 * U;
        static const char *const under[10] = {"", "", "A B C", "D E F", "G H I", "J K L", "M N O", "P Q R S", "T U V", "W X Y Z"};
        const char *sub = k->round && k->kind == K_CHAR ? under[k->label[0] - '0'] : "";
        text(cr, k->round && k->kind == K_CHAR ? "Inter Display Medium" : "Inter Medium", size, 0, k->label, kx, ky - (*sub ? 6 * U : 0), 1, on ? P_INK : P_WHITE, pa);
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
    A.redraw = 1;
}

static void phone_move(double x, double y) {
    if (!P.down) return;
    double t = now_s(), U = P.W / 360;
    P.vy = 0.6 * P.vy + 0.4 * (y - P.y) / fmax(t - P.t, 0.004);
    P.y = y;
    P.t = t;
    if (!P.moved && fabs(y - P.y0) > 10 * U && P.key < 0) P.moved = 1;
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
    if (!open) wipe_password();
    else if (A.live) submit();  /* no password to ask for */
}
