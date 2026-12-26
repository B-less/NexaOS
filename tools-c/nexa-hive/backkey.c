/* back_key: the key XF86Back, with the number a phone's own Back button has.
 * NexaOS's apps go by the key's name, Android (Waydroid) by its number. */
#define _GNU_SOURCE  /* memfd_create */
#include <gdk/gdkwayland.h>
#include <linux/input-event-codes.h>
#include <string.h>
#include <sys/mman.h>
#include <unistd.h>
#include "virtual-keyboard-unstable-v1-client-protocol.h"
#include "backkey.h"

/* Wayland's numbers are xkb's less 8. */
_Static_assert(KEY_BACK == 158, "the keymap below says 166");
static const char KEYMAP[] =
    "xkb_keymap {\n"
    "xkb_keycodes \"nexa\" { minimum = 8; maximum = 255; <BACK> = 166; };\n"
    "xkb_types \"nexa\" { include \"complete\" };\n"
    "xkb_compatibility \"nexa\" { include \"complete\" };\n"
    "xkb_symbols \"nexa\" { key <BACK> { [ XF86Back ] }; };\n"
    "};\n";

static struct zwp_virtual_keyboard_manager_v1 *manager;

static void on_global(void *d, struct wl_registry *r, uint32_t name, const char *interface, uint32_t version)
{
    if (!strcmp(interface, zwp_virtual_keyboard_manager_v1_interface.name)) manager = wl_registry_bind(r, name, &zwp_virtual_keyboard_manager_v1_interface, 1);
}
static void on_global_gone(void *d, struct wl_registry *r, uint32_t name) {}
static const struct wl_registry_listener globals = {on_global, on_global_gone};

int back_key(void)
{
    static int looked;
    GdkDisplay *g = gdk_display_get_default();
    if (!GDK_IS_WAYLAND_DISPLAY(g)) return 0;
    struct wl_display *wl = gdk_wayland_display_get_wl_display(g);
    struct wl_seat *seat = gdk_wayland_seat_get_wl_seat(gdk_display_get_default_seat(g));
    if (!looked) {
        looked = 1;
        struct wl_registry *r = wl_display_get_registry(wl);
        wl_registry_add_listener(r, &globals, NULL);
        wl_display_roundtrip(wl);
        wl_registry_destroy(r);
    }
    if (!manager || !seat) return 0;
    int fd = memfd_create("nexa-back", MFD_CLOEXEC);
    if (fd < 0) return 0;
    if (write(fd, KEYMAP, sizeof KEYMAP) != (ssize_t)sizeof KEYMAP) {
        close(fd);
        return 0;
    }
    struct zwp_virtual_keyboard_v1 *k = zwp_virtual_keyboard_manager_v1_create_virtual_keyboard(manager, seat);
    uint32_t ms = (uint32_t)(g_get_monotonic_time() / 1000);
    zwp_virtual_keyboard_v1_keymap(k, WL_KEYBOARD_KEYMAP_FORMAT_XKB_V1, fd, sizeof KEYMAP);
    zwp_virtual_keyboard_v1_key(k, ms, KEY_BACK, WL_KEYBOARD_KEY_STATE_PRESSED);
    zwp_virtual_keyboard_v1_key(k, ms + 20, KEY_BACK, WL_KEYBOARD_KEY_STATE_RELEASED);
    zwp_virtual_keyboard_v1_destroy(k);
    wl_display_flush(wl);
    close(fd);
    return 1;
}
