/* lens.h: the message a panel sends, kept to what the plugin accepts, sent
 * only on change, and tried again (at most every 5 s) when Hyprland has no
 * lens plugin. A stand-in Hyprland socket in a thread answers. */
#include <pthread.h>
#include <sys/stat.h>

#include "lens.h"

static int fails;
#define CHECK(c, m) do { if (c) printf("PASS %s\n", m); else { printf("FAIL %s\n", m); fails++; } } while (0)

static char got[16][512];
static int ngot;
static const char *answer = "ok";
static int listener;

static void *serve(void *d)
{
    for (;;) {
        int fd = accept(listener, NULL, NULL);
        if (fd < 0) return NULL;
        char buf[512];
        ssize_t n = read(fd, buf, sizeof buf - 1);
        if (n > 0 && ngot < 16) buf[n] = 0, snprintf(got[ngot++], sizeof got[0], "%s", buf);
        if (write(fd, answer, strlen(answer)) < 0) {}
        close(fd);
    }
}

int main(void)
{
    char dir[] = "/tmp/lens-test-XXXXXX";
    if (!mkdtemp(dir)) return 1;
    char hypr[64], sock[96];
    snprintf(hypr, sizeof hypr, "%s/hypr/sigX", dir);
    g_mkdir_with_parents(hypr, 0700);
    snprintf(sock, sizeof sock, "%s/.socket.sock", hypr);
    struct sockaddr_un a = {.sun_family = AF_UNIX};
    snprintf(a.sun_path, sizeof a.sun_path, "%s", sock);
    listener = socket(AF_UNIX, SOCK_STREAM, 0);
    if (bind(listener, (struct sockaddr *)&a, sizeof a) || listen(listener, 8)) return 1;
    pthread_t t;
    pthread_create(&t, NULL, serve, NULL);
    g_setenv("XDG_RUNTIME_DIR", dir, TRUE);

    struct nexa_lens l = {0};
    const double hex[] = {38, 3, 68, 21, 68, 200, 38, 218, 8, 200, 8, 21};
    /* on Sway: nothing sent */
    g_unsetenv("HYPRLAND_INSTANCE_SIGNATURE");
    GString *s = nexa_lens_begin("nexa-orbit");
    nexa_lens_shape(s, hex, 6);
    nexa_lens_send(&l, s);
    CHECK(ngot == 0, "on Sway: nothing sent");

    g_setenv("HYPRLAND_INSTANCE_SIGNATURE", "sigX", TRUE);
    s = nexa_lens_begin("nexa-orbit");
    nexa_lens_shape(s, hex, 6);
    nexa_lens_send(&l, s);
    CHECK(ngot == 1 && !strcmp(got[0], "dispatch nexalens layer=nexa-orbit 38.0,3.0 68.0,21.0 68.0,200.0 38.0,218.0 8.0,200.0 8.0,21.0;"),
          "Orbit's rail, as the plugin reads it");
    s = nexa_lens_begin("nexa-orbit");
    nexa_lens_shape(s, hex, 6);
    nexa_lens_send(&l, s);
    CHECK(ngot == 1, "the same again: not sent");
    s = nexa_lens_begin("nexa-orbit");
    nexa_lens_send(&l, s);
    CHECK(ngot == 2 && !strcmp(got[1], "dispatch nexalens layer=nexa-orbit"), "no shapes: sent (the lens off)");

    /* kept to what the plugin takes */
    s = nexa_lens_begin("nexa deck;dispatch exit");
    CHECK(!strcmp(s->str, "dispatch nexalens layer=nexadeckdispatchexit"), "a layer name can't add commands");
    const double two[] = {0, 0, 1, 1}, nine[18] = {0}, bad[] = {0, 0, NAN, 1, 2, 2};
    nexa_lens_shape(s, two, 2);
    nexa_lens_shape(s, nine, 9);
    nexa_lens_shape(s, bad, 3);
    CHECK(!strchr(s->str, ','), "fewer than 3 points, more than 8 or not numbers: left out");
    for (int i = 0; i < 20; i++) nexa_lens_shape(s, hex, 6);
    int shapes = 0, points = 0;
    for (const char *p = s->str; *p; p++) shapes += *p == ';', points += *p == ',';
    CHECK(shapes == 10 && points == 60, "no more shapes or points than the plugin takes (64 points)");
    g_string_free(s, TRUE);
    const double tri[] = {0, 0, 1, 0, 0, 1};
    s = nexa_lens_begin("x");
    for (int i = 0; i < 20; i++) nexa_lens_shape(s, tri, 3);
    shapes = 0;
    for (const char *p = s->str; *p; p++) shapes += *p == ';';
    CHECK(shapes == 16, "...and no more than 16 shapes");
    g_string_free(s, TRUE);

    /* Hyprland without the lens plugin */
    answer = "Invalid dispatcher";
    struct nexa_lens d = {0};
    s = nexa_lens_begin("nexa-deck");
    nexa_lens_shape(s, tri, 3);
    nexa_lens_send(&d, s);
    s = nexa_lens_begin("nexa-deck");
    nexa_lens_shape(s, tri, 3);
    nexa_lens_send(&d, s);
    CHECK(ngot == 3 && !d.last, "no lens plugin: tried once, not again straight away");
    d.failed_at -= 6 * G_USEC_PER_SEC;
    answer = "ok";
    s = nexa_lens_begin("nexa-deck");
    nexa_lens_shape(s, tri, 3);
    nexa_lens_send(&d, s);
    CHECK(ngot == 4 && d.last && !d.failed, "...tried again after 5 s, and taken");

    printf("\n%d failure(s)\n", fails);
    unlink(sock);
    return fails != 0;
}
