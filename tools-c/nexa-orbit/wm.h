/* nexa-orbit: the window manager, for both sessions NexaOS runs (Sway and
 * Hyprland). Windows are named in commands by their numeric id (Sway's
 * con_id, Hyprland's address), never by text a window chose itself. */
#ifndef NEXA_ORBIT_WM_H
#define NEXA_ORBIT_WM_H

#define WM_MAX_WIN 128

struct wm_win {
    char app_id[128];   /* as the window gives it (lowercased) */
    unsigned long id;   /* Sway con_id / Hyprland address */
    int pid;
    int minimized, focused, urgent;
    int rank;           /* 0 = most recently in front */
    int ws;             /* its workspace number (Strata's layer); 0 if none */
    char title[256];    /* as the window gives it (Constellation) */
    char capture[64];   /* its ext-foreign-toplevel identifier, for grim -T (Constellation's previews); "" if unknown */
};

enum { WM_NONE, WM_SWAY, WM_HYPRLAND };

int wm_kind(void);
/* Every app window, including minimised ones. Count, or -1 if the
 * compositor didn't answer. */
int wm_windows(struct wm_win *out, int max);
/* Bring this window forward (out of minimised). 0 on success. */
int wm_focus(const struct wm_win *w);
int wm_close(const struct wm_win *w);
/* A socket that becomes readable when windows change; -1 if none. */
int wm_event_fd(void);
/* Reads what's waiting (Hyprland: notes urgent windows). 1 if windows may
 * have changed, 2 if the workspace on screen may have too, -1 when the
 * socket closed. */
int wm_event_read(int fd);
/* Strata: the focused workspace's number (0 if it has none, -1 if the
 * compositor didn't answer); go to a workspace by number; take the window
 * in front there and follow it. 0 on success. */
int wm_workspace(void);
int wm_workspace_go(int num);
int wm_workspace_carry(int num);
/* Move a window to workspace num without following it (Sway only; the
 * phone's home, nexa-hive, gives every app its own). */
int wm_move(const struct wm_win *w, int num);
/* Hyprland with NexaOS's plugin (tools-cpp/nexa-hypr): the next window of
 * this app (class; NULL for any) pops in from (x, y) on the layer surface
 * `layer`. Does nothing elsewhere, or without the plugin. */
void wm_launch_from(double x, double y, const char *layer, const char *cls);
/* Tells NexaOS's Hyprland plugin where each app's icon is (n = 0: none,
 * e.g. folded away), so windows minimise into it and close toward it.
 * Sent only when it changed; nothing on Sway or without the plugin. */
void wm_set_icons(const char *layer, int n, const char *const *cls, const double *x, const double *y);
#endif
