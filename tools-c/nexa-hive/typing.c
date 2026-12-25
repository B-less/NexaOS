/* typing: when does a text field have the cursor? The compositor tells its
 * input method, so nexa-hive registers as one. It only listens: the letters
 * come from the on-screen keyboard (wvkbd) as key presses. */
#include <gdk/gdkwayland.h>
#include <string.h>
#include "input-method-unstable-v2-client-protocol.h"
#include "typing.h"

static struct zwp_input_method_manager_v2 *manager;
static struct zwp_input_method_v2 *method;
static void (*tell)(int);
static int now, next, entered;

static void on_activate(void *d, struct zwp_input_method_v2 *m) { next = entered = 1; }
static void on_deactivate(void *d, struct zwp_input_method_v2 *m) { next = 0; }
static void on_text(void *d, struct zwp_input_method_v2 *m, const char *t, uint32_t cursor, uint32_t anchor) {}
static void on_cause(void *d, struct zwp_input_method_v2 *m, uint32_t cause) {}
static void on_type(void *d, struct zwp_input_method_v2 *m, uint32_t hint, uint32_t purpose) {}
static void on_done(void *d, struct zwp_input_method_v2 *m)
{
    int say = next != now || (next && entered);
    now = next;
    entered = 0;
    if (say) tell(now);
}
/* Another input method is there already. */
static void on_unavailable(void *d, struct zwp_input_method_v2 *m)
{
    g_printerr("nexa-hive: another input method runs; the keyboard won't open by itself\n");
    zwp_input_method_v2_destroy(method);
    method = NULL;
}
static const struct zwp_input_method_v2_listener events = {on_activate, on_deactivate, on_text, on_cause, on_type, on_done, on_unavailable};

static void on_global(void *d, struct wl_registry *r, uint32_t name, const char *interface, uint32_t version)
{
    if (!strcmp(interface, zwp_input_method_manager_v2_interface.name)) manager = wl_registry_bind(r, name, &zwp_input_method_manager_v2_interface, 1);
}
static void on_global_gone(void *d, struct wl_registry *r, uint32_t name) {}
static const struct wl_registry_listener globals = {on_global, on_global_gone};

int typing_watch(void (*changed)(int on))
{
    GdkDisplay *g = gdk_display_get_default();
    if (!GDK_IS_WAYLAND_DISPLAY(g)) return 0;
    struct wl_display *wl = gdk_wayland_display_get_wl_display(g);
    struct wl_seat *seat = gdk_wayland_seat_get_wl_seat(gdk_display_get_default_seat(g));
    tell = changed;
    wl_registry_add_listener(wl_display_get_registry(wl), &globals, NULL);
    wl_display_roundtrip(wl);
    if (!manager || !seat) return 0;
    method = zwp_input_method_manager_v2_get_input_method(manager, seat);
    zwp_input_method_v2_add_listener(method, &events, NULL);
    return 1;
}
