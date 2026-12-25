/* The lock screen on a phone (NEXA_PHONE=1, set by nexa-desktop): included
 * by nexa-locker.c, and nothing like its PC layout. The home's sky; the
 * hours over the minutes; what arrived, as cards. Drag up to open. An
 * account with a password gets a pad there: ten digit cells in a comb, or
 * letters. The locker draws the pad itself, since nothing else may show
 * above a locked screen. */

enum { K_CHAR, K_DEL, K_OK, K_LETTERS, K_DIGITS, K_SHIFT, K_SYMBOLS, K_SPACE };
struct key { double x, y, w, h; int kind, hex; char label[8]; };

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
} P = {.key = -1};

static void phone_init(void) {
    nexa_spring_init(&P.lift, NEXA_SPRING_SNAPPY, 0);
    P.at = now_s();
}

/* A real keyboard's key: the pad comes up. */
static void phone_type(void) { if (!A.live) P.lift.target = 1; }

static void phone_cancel(void) {
    P.down = 0;
    P.key = -1;
    P.lift.target = P.lift.value > 0.5;
    A.redraw = 1;
}

static int phone_moving(void) {
    return P.down || fabs(P.lift.value - P.lift.target) > 0.002 || fabs(P.lift.velocity) > 0.01;
}

static void phone_step(void) {
    double t = now_s();
    if (!P.down || !P.moved) {
        if (reduce_motion()) nexa_spring_snap(&P.lift);
        else nexa_spring_step(&P.lift, clampd(t - P.at, 0, 0.05));
    }
    P.at = t;
}

static void add_key(double x, double y, double w, double h, int hex, int kind, const char *label) {
    if (P.nkeys == 48) return;
    struct key *k = &P.keys[P.nkeys++];
    *k = (struct key){.x = x, .y = y, .w = w, .h = h, .hex = hex, .kind = kind};
    snprintf(k->label, sizeof k->label, "%s", label);
}

/* Where the keys are with the pad up. */
static void phone_keys(double W, double H) {
    double U = W / 360;
    P.nkeys = 0;
    if (P.page == 0) {
        /* 1 2 3 / 4 5 / 6 7 8 / 9 0, nested. */
        double hw = 84 * U, gap = 7 * U, r = hw / sqrt(3), step = (hw + gap) * sqrt(3) / 2, top = H - 412 * U;
        for (int i = 0; i < 10; i++) {
            int k = i % 5, row = i / 5 * 2 + (k >= 3), col = k >= 3 ? k - 3 : k, n = k >= 3 ? 2 : 3;
            char l[2] = {"1234567890"[i], 0};
            add_key(W / 2 + (col - (n - 1) / 2.0) * (hw + gap), top + r + row * step, r, 0, 1, K_CHAR, l);
        }
        double y = H - 62 * U;
        add_key(20 * U, y, 90 * U, 44 * U, 0, K_LETTERS, "abc");
        add_key(W / 2 - 60 * U, y, 120 * U, 44 * U, 0, K_OK, "Open");
        add_key(W - 110 * U, y, 90 * U, 44 * U, 0, K_DEL, "Delete");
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
        if (k->hex ? hex_inside(x - k->x, y - k->y, k->w) : x >= k->x - 2 && x < k->x + k->w + 2 && y >= k->y - 3 && y < k->y + k->h + 3) return i;
    }
    return -1;
}

static void phone_cell(cairo_t *cr, double cx, double cy, double r) {
    /* The PC's hexagons are sharp; the phone's are round-cornered. */
    double px[6], py[6];
    for (int i = 0; i < 6; i++) { px[i] = cx + r * cos(-M_PI / 2 + i * M_PI / 3); py[i] = cy + r * sin(-M_PI / 2 + i * M_PI / 3); }
    cairo_new_path(cr);
    for (int i = 0; i < 6; i++) {
        int p = (i + 5) % 6, n = (i + 1) % 6;
        double k = 0.2, ax = px[i] + (px[p] - px[i]) * k, ay = py[i] + (py[p] - py[i]) * k;
        double bx = px[i] + (px[n] - px[i]) * k, by = py[i] + (py[n] - py[i]) * k;
        if (i) cairo_line_to(cr, ax, ay); else cairo_move_to(cr, ax, ay);
        cairo_curve_to(cr, ax + (px[i] - ax) * 0.6, ay + (py[i] - ay) * 0.6, bx + (px[i] - bx) * 0.6, by + (py[i] - by) * 0.6, bx, by);
    }
    cairo_close_path(cr);
}

static const rgb P_WHITE = {1, 1, 1}, P_INK = {0.09, 0.06, 0.16}, P_CORAL = {0.93, 0.27, 0.48};

static void phone_cards(cairo_t *cr, double W, double y, double U, double alpha) {
    const struct waiting *w = &A.waiting;
    for (int i = 0; i < w->n && i < 3; i++) {
        const struct waiting_app *a = &w->app[i];
        double h = (a->summary[0] ? 58 : 42) * U, slide = (1 - smooth((now_s() - a->shown_at) / 0.35)) * 24 * U;
        char head[96];
        rounded_rect(cr, 18 * U, y + slide, W - 36 * U, h, 18 * U);
        set_rgb(cr, P_WHITE, 0.16 * alpha);
        cairo_fill(cr);
        phone_cell(cr, 40 * U, y + slide + h / 2, 7 * U);
        set_rgb(cr, a->critical ? P_CORAL : P_WHITE, 0.95 * alpha);
        cairo_fill(cr);
        if (a->count > 1) snprintf(head, sizeof head, "%s  \xc2\xb7  %d", a->app, a->count);
        else snprintf(head, sizeof head, "%s", a->app);
        text_fit(cr, "Inter Semi-Bold", 14 * U, head, 58 * U, y + slide + (a->summary[0] ? 19 * U : h / 2), W - 94 * U, P_WHITE, alpha);
        if (a->summary[0]) text_fit(cr, "Inter", 13 * U, a->summary, 58 * U, y + slide + 39 * U, W - 94 * U, P_WHITE, 0.85 * alpha);
        y += h + 8 * U;
    }
    if (w->apps > 3) {
        char more[48];
        snprintf(more, sizeof more, "and %d more app%s", w->apps - 3, w->apps == 4 ? "" : "s");
        text(cr, "Inter Medium", 13 * U, 0, more, 22 * U, y + 10 * U, 0, P_WHITE, 0.8 * alpha);
    }
}

static void draw_phone(cairo_t *cr, struct output *o, double W, double H) {
    double U = W / 360, t = now_s();
    char buf[96];
    P.W = W;
    P.H = H;
    double lift = P.lift.value, gone = 0;
    if (A.unlock_at > 0) gone = reduce_motion() ? 0 : clampd(nexa_spring_curve(t - (A.unlock_at - UNLOCK_S), NEXA_SPRING_SMOOTH, 0), 0, 1);
    double up = clampd(lift, -0.1, 1.1), a = clampd(1 - 1.6 * up, 0, 1) * (1 - gone);
    double shake = t - A.wrong_at < 0.6 ? sin((t - A.wrong_at) * 46) * exp(-(t - A.wrong_at) * 6) * 12 * U : 0;

    /* The status line. */
    double x = W - 16 * U;
    if (A.tm.bat >= 0) {
        snprintf(buf, sizeof buf, "%s%d%%", !strcmp(A.tm.bat_state, "Charging") ? "+" : "", A.tm.bat);
        x -= text(cr, "Inter Semi-Bold", 12 * U, 0, buf, x, 14 * U, 2, P_WHITE, 0.95) + 10 * U;
    }

    /* The hours, and the minutes under them. */
    time_t wall = time(NULL);
    struct tm tmv;
    localtime_r(&wall, &tmv);
    double y = -(up * 120 + gone * 260) * U;
    if (a > 0) {
        char hh[4], mm[4];
        nexa_clock(&tmv, hh, mm);
        text(cr, "Inter Display Black", 168 * U, 0, hh, 14 * U, y + 118 * U, 0, P_WHITE, a);
        text(cr, "Inter Display Thin", 168 * U, 0, mm, 14 * U, y + 252 * U, 0, P_WHITE, a);
        strftime(buf, sizeof buf, "%A, %e %B", &tmv);
        for (char *q = buf; *q; q++) if (q[0] == ' ' && q[1] == ' ') memmove(q, q + 1, strlen(q));
        text(cr, "Inter Semi-Bold", 17 * U, 0, buf, 22 * U, y + 344 * U, 0, P_WHITE, a);
        phone_cards(cr, W, y + 376 * U, U, a);
        /* The handle: the Cell, whole, that the finger lifts. */
        double hy = H - 74 * U - up * 160 * U;
        phone_cell(cr, W / 2, hy, 26 * U * (1 + 0.25 * up));
        set_rgb(cr, P_WHITE, 0.95 * a);
        cairo_fill(cr);
        cairo_move_to(cr, W / 2 - 8 * U, hy + 4 * U);
        cairo_line_to(cr, W / 2, hy - 5 * U);
        cairo_line_to(cr, W / 2 + 8 * U, hy + 4 * U);
        cairo_set_line_width(cr, 3 * U);
        cairo_set_line_cap(cr, CAIRO_LINE_CAP_ROUND);
        cairo_set_line_join(cr, CAIRO_LINE_JOIN_ROUND);
        set_rgb(cr, P_INK, a);
        cairo_stroke(cr);
        text(cr, "Inter Medium", 14 * U, 0, "Slide up to open", W / 2, H - 28 * U, 1, P_WHITE, 0.9 * a);
        /* Turning the phone off never needs the password. */
        int armed = A.armed == P_OFF && t - A.armed_at < 4;
        P.power = (struct rect){W - 66 * U, H - 100 * U, 52 * U, 52 * U};
        double qx = W - 40 * U, qy = H - 74 * U;
        phone_cell(cr, qx, qy, 20 * U);
        set_rgb(cr, armed ? P_CORAL : P_WHITE, (armed ? 1 : 0.16) * a);
        cairo_fill(cr);
        draw_power_icon(cr, P_OFF, qx, qy, 15 * U, P_WHITE, a);
        if (armed) text(cr, "Inter Medium", 12 * U, 0, "Tap again", qx, qy + 32 * U, 1, P_WHITE, a);
    }

    /* The pad. */
    double pa = clampd((up - 0.35) * 1.8, 0, 1) * (1 - gone);
    if (pa <= 0 || A.live) return;
    double off = (1 - up) * 90 * U - gone * 60 * U, top = P.page ? H - 420 * U : H - 540 * U;
    cairo_save(cr);
    cairo_translate(cr, 0, off);
    char h2[4], m2[4];
    nexa_clock(&tmv, h2, m2);
    snprintf(buf, sizeof buf, "%s:%s", h2, m2);
    text(cr, "Inter Semi-Bold", 14 * U, 0, buf, W / 2, 40 * U - off, 1, P_WHITE, pa);
    text(cr, "Inter Display Bold", 25 * U, 0, A.display_name, W / 2, top, 1, P_WHITE, pa);
    rgb sc = P_WHITE;
    if (A.unlock_at > 0) snprintf(buf, sizeof buf, "Open");
    else if (A.checking) snprintf(buf, sizeof buf, "Checking...");
    else if (A.cooldown_until > t) snprintf(buf, sizeof buf, "Too many tries. Wait %d s", (int)ceil(A.cooldown_until - t));
    else if (t - A.wrong_at < 4) snprintf(buf, sizeof buf, "That's not it. Try again");
    else snprintf(buf, sizeof buf, P.page ? "Enter your password" : "Enter your PIN, or tap abc");
    text(cr, "Inter Medium", 14 * U, 0, buf, W / 2, top + 30 * U, 1, sc, 0.92 * pa);
    int shown = A.pw_chars > 14 ? 14 : A.pw_chars;
    double dots = top + 66 * U, st = 20 * U;
    if (A.checking) {
        for (int i = 0; i < 3; i++) {
            double ph = 0.5 + 0.5 * sin(t * 7 - i * 0.9);
            phone_cell(cr, W / 2 + (i - 1) * 24 * U, dots, (6 + 2 * ph) * U);
            set_rgb(cr, P_WHITE, (0.4 + 0.6 * ph) * pa);
            cairo_fill(cr);
        }
    } else if (!shown) {
        rounded_rect(cr, W / 2 - 60 * U + shake, dots - 1.5 * U, 120 * U, 3 * U, 1.5 * U);
        set_rgb(cr, t - A.wrong_at < 1.2 ? P_CORAL : P_WHITE, 0.6 * pa);
        cairo_fill(cr);
    } else for (int i = 0; i < shown; i++) {
        double r = 7 * U;
        if (i == shown - 1 && t - A.typed_at < 0.2) r *= 1 + 0.5 * (1 - (t - A.typed_at) / 0.2);
        phone_cell(cr, W / 2 + shake + (i - (shown - 1) / 2.0) * st, dots, r);
        set_rgb(cr, P_WHITE, pa);
        cairo_fill(cr);
    }
    phone_keys(W, H);
    for (int i = 0; i < P.nkeys; i++) {
        const struct key *k = &P.keys[i];
        int hot = P.down && P.key == i, main_ = k->kind == K_OK, on = k->kind == K_SHIFT && P.page == 2;
        double kx = k->hex ? k->x : k->x + k->w / 2, ky = k->hex ? k->y : k->y + k->h / 2;
        if (k->hex) phone_cell(cr, kx, ky, k->w * (hot ? 0.93 : 1));
        else rounded_rect(cr, k->x, k->y, k->w, k->h, k->kind == K_CHAR ? 9 * U : 14 * U);
        if (main_ || hot) set_rgb(cr, P_CORAL, (hot && main_ ? 0.8 : 1) * pa);
        else if (on) set_rgb(cr, P_WHITE, 0.9 * pa);
        else set_rgb(cr, P_WHITE, (k->kind == K_CHAR ? 0.18 : 0.1) * pa);
        cairo_fill(cr);
        double size = k->hex ? 30 * U : k->kind == K_CHAR ? 20 * U : k->w < 60 * U ? 12 * U : 14 * U;
        text(cr, k->hex ? "Inter Display Medium" : "Inter Medium", size, 0, k->label, kx, ky, 1, on ? P_INK : P_WHITE, pa);
    }
    cairo_restore(cr);
}

/* ---------- the finger ---------- */

static void phone_down(double x, double y) {
    if (A.tr != TR_NONE || A.unlock_at > 0 || !P.W) return;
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
