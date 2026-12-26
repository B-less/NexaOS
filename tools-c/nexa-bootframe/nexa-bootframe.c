/* nexa-bootframe: the last picture of a phone's boot animation (bootsplash-
 * phone.h), behind everything on the desktop. Sway takes the screen seconds
 * before the lock screen can draw on a slow phone; with this it isn't black in
 * between. It has to be there at once, so it is small and draws the picture
 * itself. It leaves when the lock screen or the home has long covered it. */
#define _GNU_SOURCE
#define NEXA_PHONE
#define main bootsplash_main
#include "../../bootsplash.c"
#undef main
#include <sys/mman.h>
#include <wayland-client.h>
#include "layer-shell.h"

#define STAY_S 60

static struct wl_compositor *compositor;
static struct wl_shm *shm;
static struct zwlr_layer_shell_v1 *shell;
static struct wl_display *display;

struct screen {
    struct wl_output *wl;
    struct wl_surface *surface;
    struct zwlr_layer_surface_v1 *layer;
    int w, h, scale;
};
static struct screen screens[8];
static int nscreens;

static void draw(struct screen *s)
{
    Canvas c;
    int w = s->w * s->scale, h = s->h * s->scale;
    if (w < 16 || h < 16 || w > 8192 || h > 8192 || canvas_init(&c, w, h) != 0) return;
    calm = 1;
    if (sky_kind < 0) sky_kind = sky_of("") & 3;
    sky_at = P_HEX_1;
    State st = {.progress = .9f, .progress_shown = .9f, .quit_at = -1};
    render(&c, P_HEX_1 + 6, &st);
    size_t size = (size_t)w * h * 4;
    int fd = memfd_create("nexa-bootframe", MFD_CLOEXEC);
    uint32_t *px = MAP_FAILED;
    if (fd >= 0 && ftruncate(fd, (off_t)size) == 0) px = mmap(NULL, size, PROT_READ | PROT_WRITE, MAP_SHARED, fd, 0);
    if (px != MAP_FAILED) {
        for (size_t i = 0; i < (size_t)w * h; i++) px[i] = 0xff000000u | (uint32_t)c.px[i * 3] << 16 | (uint32_t)c.px[i * 3 + 1] << 8 | c.px[i * 3 + 2];
        munmap(px, size);
        struct wl_shm_pool *pool = wl_shm_create_pool(shm, fd, (int32_t)size);
        struct wl_buffer *b = wl_shm_pool_create_buffer(pool, 0, w, h, w * 4, WL_SHM_FORMAT_XRGB8888);
        wl_shm_pool_destroy(pool);
        wl_surface_set_buffer_scale(s->surface, s->scale);
        wl_surface_attach(s->surface, b, 0, 0);
        wl_surface_damage_buffer(s->surface, 0, 0, w, h);
        wl_surface_commit(s->surface);
    }
    if (fd >= 0) close(fd);
    free(c.px);
    free(c.bg);
}

static void on_configure(void *d, struct zwlr_layer_surface_v1 *l, uint32_t serial, uint32_t w, uint32_t h)
{
    struct screen *s = d;
    zwlr_layer_surface_v1_ack_configure(l, serial);
    if ((int)w == s->w && (int)h == s->h) return;
    s->w = (int)w;
    s->h = (int)h;
    draw(s);
}
static void on_closed(void *d, struct zwlr_layer_surface_v1 *l) { exit(0); }
static const struct zwlr_layer_surface_v1_listener layer_events = {on_configure, on_closed};

static void on_geometry(void *d, struct wl_output *o, int32_t x, int32_t y, int32_t w, int32_t h, int32_t sub, const char *a, const char *b, int32_t t) {}
static void on_mode(void *d, struct wl_output *o, uint32_t f, int32_t w, int32_t h, int32_t r) {}
static void on_done(void *d, struct wl_output *o) {}
static void on_scale(void *d, struct wl_output *o, int32_t n) { ((struct screen *)d)->scale = n > 0 ? n : 1; }
static const struct wl_output_listener output_events = {.geometry = on_geometry, .mode = on_mode, .done = on_done, .scale = on_scale};

static void on_global(void *d, struct wl_registry *r, uint32_t name, const char *kind, uint32_t version)
{
    if (!strcmp(kind, wl_compositor_interface.name)) compositor = wl_registry_bind(r, name, &wl_compositor_interface, 4);
    else if (!strcmp(kind, wl_shm_interface.name)) shm = wl_registry_bind(r, name, &wl_shm_interface, 1);
    else if (!strcmp(kind, zwlr_layer_shell_v1_interface.name)) shell = wl_registry_bind(r, name, &zwlr_layer_shell_v1_interface, 1);
    else if (!strcmp(kind, wl_output_interface.name) && nscreens < 8) {
        struct screen *s = &screens[nscreens++];
        s->scale = 1;
        s->wl = wl_registry_bind(r, name, &wl_output_interface, 2);
        wl_output_add_listener(s->wl, &output_events, s);
    }
}
static void on_global_gone(void *d, struct wl_registry *r, uint32_t name) {}
static const struct wl_registry_listener globals = {on_global, on_global_gone};

int main(void)
{
    display = wl_display_connect(NULL);
    if (!display) return 1;
    wl_registry_add_listener(wl_display_get_registry(display), &globals, NULL);
    wl_display_roundtrip(display);
    wl_display_roundtrip(display);  /* the screens' scales */
    if (!compositor || !shm || !shell) return 1;
    for (int i = 0; i < nscreens; i++) {
        struct screen *s = &screens[i];
        s->surface = wl_compositor_create_surface(compositor);
        struct wl_region *none = wl_compositor_create_region(compositor);
        wl_surface_set_input_region(s->surface, none);
        wl_region_destroy(none);
        s->layer = zwlr_layer_shell_v1_get_layer_surface(shell, s->surface, s->wl, ZWLR_LAYER_SHELL_V1_LAYER_BACKGROUND, "nexa-bootframe");
        zwlr_layer_surface_v1_set_anchor(s->layer, 15);
        zwlr_layer_surface_v1_set_exclusive_zone(s->layer, -1);
        zwlr_layer_surface_v1_add_listener(s->layer, &layer_events, s);
        wl_surface_commit(s->surface);
    }
    alarm(STAY_S);  /* and the end */
    while (wl_display_dispatch(display) >= 0) {}
    return 0;
}
