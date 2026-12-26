/* A phone that starts asks for the PIN before anything of its owner's can be
 * read: their files are encrypted (power/nexa-open-private). There is no
 * desktop yet, so this is the lock screen's pad (phone.h) drawn straight on
 * the screen (/dev/fb0) and worked by the kernel's own touch and key events.
 *   nexa-locker --disk /dev/PARTITION
 * 0: /dev/mapper/nexa-private is open; 3: "turn off"; 2: no screen to ask on. */
#include <linux/fb.h>
#include <linux/input.h>
#include <sys/ioctl.h>

#define MAX_INPUT 16

/* In the forked child of submit(): 1 if the password opens the partition. */
static int disk_check(void) {
    int p[2];
    if (pipe2(p, O_CLOEXEC) < 0) return 0;
    pid_t pid = fork();
    if (pid == 0) {
        sigset_t none;
        sigemptyset(&none);
        sigprocmask(SIG_SETMASK, &none, NULL);
        dup2(p[0], 0);
        execlp("cryptsetup", "cryptsetup", "open", "-q", "--disable-keyring", "--allow-discards", "--tries", "1",
               "--key-file", "-", A.disk, "nexa-private", (char *)NULL);
        _exit(127);
    }
    close(p[0]);
    int sent = pid > 0 && write(p[1], A.pw, A.pw_len) == (ssize_t)A.pw_len;
    close(p[1]);
    int st = 0;
    while (pid > 0 && waitpid(pid, &st, 0) < 0 && errno == EINTR) {}
    return sent && WIFEXITED(st) && WEXITSTATUS(st) == 0;
}

static struct {
    int fb, stride;
    uint8_t *mem;
    size_t size;
    struct fb_var_screeninfo v;
    cairo_surface_t *cs, *bg, *scene;
    int w, h, left;              /* the picture: a phone's shape in the middle of a wide screen */
    struct {
        int fd, touch;           /* touch: it points, with these ranges */
        char path[32];
        int x0, x1, y0, y1;
    } in[MAX_INPUT];
    double fx, fy;               /* the finger, 0..1 of the screen */
    int down, was_down, moved;
} D = {.fb = -1};

static int disk_screen(void) {
    struct fb_fix_screeninfo f;
    D.fb = open("/dev/fb0", O_RDWR | O_CLOEXEC);
    if (D.fb < 0 || ioctl(D.fb, FBIOGET_FSCREENINFO, &f) || ioctl(D.fb, FBIOGET_VSCREENINFO, &D.v)) return -1;
    if (D.v.bits_per_pixel != 32 && D.v.bits_per_pixel != 16) return -1;
    D.stride = (int)f.line_length;
    D.size = (size_t)f.line_length * D.v.yres;
    D.mem = mmap(NULL, D.size, PROT_READ | PROT_WRITE, MAP_SHARED, D.fb, 0);
    if (D.mem == MAP_FAILED) return -1;
    D.w = (int)D.v.xres;
    D.h = (int)D.v.yres;
    if (D.h * 10 < D.w * 17) D.w = D.h / 2;
    D.left = ((int)D.v.xres - D.w) / 2;
    D.cs = cairo_image_surface_create(CAIRO_FORMAT_RGB24, D.w, D.h);
    memset(D.mem, 0, D.size);
    return cairo_surface_status(D.cs) == CAIRO_STATUS_SUCCESS ? 0 : -1;
}

static void disk_draw(void) {
    double began = now_s();
    phone_step();
    if (!D.bg || phone_sky_moved() || A.unlock_at > 0) {
        if (D.bg) cairo_surface_destroy(D.bg);
        D.bg = make_background(D.w, D.h, 1);
    }
    cairo_t *cr = cairo_create(D.cs);
    render_frame(cr, NULL, D.bg, &D.scene, NULL, D.w, D.h, 1);
    cairo_destroy(cr);
    cairo_surface_flush(D.cs);
    const uint8_t *px = cairo_image_surface_get_data(D.cs);
    int st = cairo_image_surface_get_stride(D.cs);
    for (int y = 0; y < D.h; y++) {
        const uint32_t *s = (const uint32_t *)(px + (size_t)y * st);
        uint8_t *line = D.mem + (size_t)y * D.stride;
        const struct fb_bitfield *r = &D.v.red, *g = &D.v.green, *b = &D.v.blue;
        if (D.v.bits_per_pixel == 32) {
            uint32_t *o = (uint32_t *)line + D.left;
            if (r->offset == 16 && g->offset == 8 && b->offset == 0) memcpy(o, s, (size_t)D.w * 4);
            else for (int x = 0; x < D.w; x++)
                o[x] = (s[x] >> 16 & 255) << r->offset | (s[x] >> 8 & 255) << g->offset | (s[x] & 255) << b->offset;
        } else {
            uint16_t *o = (uint16_t *)line + D.left;
            for (int x = 0; x < D.w; x++)
                o[x] = (uint16_t)((s[x] >> 16 & 255) >> (8 - r->length) << r->offset |
                                  (s[x] >> 8 & 255) >> (8 - g->length) << g->offset | (s[x] & 255) >> (8 - b->length) << b->offset);
        }
    }
    phone_drew(now_s() - began);
    A.redraw = 0;
}

#define HAS(bits, n) ((bits)[(n) / 8] >> ((n) % 8) & 1)

/* Touch screens, pens and keyboards, also ones that come later. */
static void disk_inputs(void) {
    glob_t g;
    if (glob("/dev/input/event*", 0, NULL, &g) != 0) return;
    for (size_t i = 0; i < g.gl_pathc; i++) {
        int known = 0, slot = -1;
        for (int k = 0; k < MAX_INPUT; k++) {
            if (!D.in[k].path[0]) { if (slot < 0) slot = k; }
            else if (!strcmp(D.in[k].path, g.gl_pathv[i])) known = 1;
        }
        if (known || slot < 0) continue;
        int fd = open(g.gl_pathv[i], O_RDONLY | O_NONBLOCK | O_CLOEXEC);
        if (fd < 0) continue;
        uint8_t keys[KEY_MAX / 8 + 1] = {0}, abs[ABS_MAX / 8 + 1] = {0};
        ioctl(fd, EVIOCGBIT(EV_KEY, sizeof keys), keys);
        ioctl(fd, EVIOCGBIT(EV_ABS, sizeof abs), abs);
        int cx = HAS(abs, ABS_X) ? ABS_X : HAS(abs, ABS_MT_POSITION_X) ? ABS_MT_POSITION_X : -1;
        D.in[slot].touch = 0;
        if (cx >= 0 && (HAS(keys, BTN_TOUCH) || HAS(keys, BTN_LEFT) || HAS(abs, ABS_MT_TRACKING_ID))) {
            struct input_absinfo x, y;
            if (ioctl(fd, EVIOCGABS(cx), &x) || ioctl(fd, EVIOCGABS(cx + 1), &y) || x.maximum <= x.minimum || y.maximum <= y.minimum) {
                close(fd);
                continue;
            }
            D.in[slot].touch = 1;
            D.in[slot].x0 = x.minimum;
            D.in[slot].x1 = x.maximum;
            D.in[slot].y0 = y.minimum;
            D.in[slot].y1 = y.maximum;
        } else if (!HAS(keys, KEY_1) || !HAS(keys, KEY_ENTER)) {
            snprintf(D.in[slot].path, sizeof D.in[slot].path, "%s", g.gl_pathv[i]);
            D.in[slot].fd = -1;  /* a power button, a sensor: nothing to read */
            close(fd);
            continue;
        }
        ioctl(fd, EVIOCGRAB, 1);  /* what is typed isn't for the console */
        D.in[slot].fd = fd;
        snprintf(D.in[slot].path, sizeof D.in[slot].path, "%s", g.gl_pathv[i]);
    }
    globfree(&g);
}

static void disk_finger(void) {
    double x = D.fx * D.v.xres - D.left, y = D.fy * D.v.yres;
    if (D.down && !D.was_down) phone_down(x, y);
    else if (!D.down && D.was_down) phone_up(x, y);
    else if (D.down && D.moved) phone_move(x, y);
    D.was_down = D.down;
    D.moved = 0;
}

static void disk_event(int i, const struct input_event *e) {
    if (e->type == EV_ABS && D.in[i].touch) {
        if (e->code == ABS_X || e->code == ABS_MT_POSITION_X) {
            D.fx = (e->value - D.in[i].x0) / (double)(D.in[i].x1 - D.in[i].x0);
            D.moved = 1;
        } else if (e->code == ABS_Y || e->code == ABS_MT_POSITION_Y) {
            D.fy = (e->value - D.in[i].y0) / (double)(D.in[i].y1 - D.in[i].y0);
            D.moved = 1;
        } else if (e->code == ABS_MT_TRACKING_ID) D.down = e->value >= 0;
    } else if (e->type == EV_KEY && D.in[i].touch) {
        if (e->code == BTN_TOUCH || e->code == BTN_LEFT) D.down = e->value != 0;
    } else if (e->type == EV_KEY && A.xkb_state) {
        xkb_keycode_t code = e->code + 8;
        if (e->value) {
            char utf8[16] = "";
            xkb_state_key_get_utf8(A.xkb_state, code, utf8, sizeof utf8);
            handle_key(xkb_state_key_get_one_sym(A.xkb_state, code), utf8);
        }
        if (e->value != 2) {
            xkb_state_update_key(A.xkb_state, code, e->value ? XKB_KEY_DOWN : XKB_KEY_UP);
            update_mods();
        }
        A.redraw = 1;
    } else if (e->type == EV_SYN && e->code == SYN_REPORT) disk_finger();
}

/* The pad is up from the start, and there is no phone to call with yet. */
static void disk_begin(void) {
    A.phone = 1;
    A.live = 0;
    A.locked = 1;
    A.pam_service = "disk";
    snprintf(A.display_name, sizeof A.display_name, "Your phone is locked");
    phone_init();
    nexa_spring_init(&P.lift, NEXA_SPRING_SNAPPY, 1);
}

static int run_disk(void) {
    wl_list_init(&A.outputs);
    A.pw = mmap(NULL, MAX_PW, PROT_READ | PROT_WRITE, MAP_PRIVATE | MAP_ANONYMOUS, -1, 0);
    if (A.pw == MAP_FAILED || disk_screen() < 0) {
        fprintf(stderr, "nexa-locker: no screen to ask for the PIN on\n");
        return 2;
    }
    mlock(A.pw, MAX_PW);
    madvise(A.pw, MAX_PW, MADV_DONTDUMP);
    load_theme();
    A.start_at = now_s();
    A.wrong_at = A.typed_at = A.armed_at = -100;
    disk_begin();
    A.xkb = xkb_context_new(XKB_CONTEXT_NO_FLAGS);
    if (A.xkb) A.keymap = xkb_keymap_new_from_names(A.xkb, NULL, XKB_KEYMAP_COMPILE_NO_FLAGS);
    if (A.keymap) A.xkb_state = xkb_state_new(A.keymap);
    A.running = 1;
    A.redraw = 1;
    time_t last = 0;
    double drawn = 0;
    while (A.running) {
        time_t s = time(NULL);
        if (s != last) {
            last = s;
            disk_inputs();
            read_telemetry();
            A.redraw = 1;
        }
        double t = now_s(), rest = fmax(1 / 60.0, 0.5 * P.cost);
        int lively = A.redraw || animating(), sky = phone_sky_moves() && t - P.sky_at >= fmax(1 / SKY_FPS, 3 * P.cost);
        if ((lively && t - drawn >= rest) || sky) {
            disk_draw();
            drawn = now_s();
        }
        if (A.unlock_at > 0 && now_s() >= A.unlock_at) return 0;
        struct pollfd fds[MAX_INPUT + 1];
        for (int i = 0; i < MAX_INPUT; i++) fds[i] = (struct pollfd){.fd = D.in[i].path[0] ? D.in[i].fd : -1, .events = POLLIN};
        fds[MAX_INPUT] = (struct pollfd){.fd = A.pam_fd, .events = POLLIN};
        if (poll(fds, MAX_INPUT + 1, lively ? 8 : phone_sky_moves() ? 30 : 200) <= 0) continue;
        if (A.pam_fd >= 0 && fds[MAX_INPUT].revents) pam_done();
        for (int i = 0; i < MAX_INPUT; i++) {
            if (!fds[i].revents) continue;
            struct input_event e[32];
            ssize_t n = read(D.in[i].fd, e, sizeof e);
            if (n <= 0 && errno != EAGAIN && errno != EINTR) {  /* unplugged */
                close(D.in[i].fd);
                D.in[i].path[0] = 0;
                continue;
            }
            for (ssize_t k = 0; k * (ssize_t)sizeof e[0] < n; k++) disk_event(i, &e[k]);
        }
    }
    return A.exit_code;
}
