// Unit tests for launch.hpp (no Hyprland needed): make test.
#include <cstdio>

#include "launch.hpp"

static int fails = 0;
#define CHECK(cond, what)                                                                                                                  \
    do {                                                                                                                                   \
        std::printf("%s %s\n", (cond) ? "PASS" : "FAIL", what);                                                                            \
        fails += !(cond);                                                                                                                  \
    } while (0)

int main() {
    using namespace nexa;
    auto l = parseLaunch("30 412 layer=nexa-orbit class=org.gnome.Nautilus", 100);
    CHECK(l && l->point.x == 30 && l->point.y == 412, "reads the point");
    CHECK(l && l->layer == "nexa-orbit" && l->cls == "org.gnome.nautilus", "reads the layer and the class (lowercase)");
    CHECK(parseLaunch("12.5 -3", 0).has_value(), "decimals and negatives are fine");
    CHECK(!parseLaunch("", 0), "nothing: refused");
    CHECK(!parseLaunch("30", 0), "one number: refused");
    CHECK(!parseLaunch("30x 4", 0), "not a number: refused");
    CHECK(!parseLaunch("nan 4", 0) && !parseLaunch("1e9 4", 0), "NaN or far away: refused");
    CHECK(!parseLaunch("1 2 colour=red", 0), "unknown words: refused");

    CHECK(matches(*l, "org.gnome.Nautilus", "", 101), "same class (any case)");
    CHECK(matches(*l, "nautilus", "", 101), "the last part of a dotted class");
    CHECK(matches(*l, "", "org.gnome.Nautilus", 101), "the initial class counts");
    CHECK(!matches(*l, "foot", "foot", 101), "another app's window doesn't take it");
    CHECK(!matches(*l, "org.gnome.Nautilus", "", 100 + LAUNCH_TTL + 1), "too late: pops in as usual");
    CHECK(!matches(*l, "org.gnome.Nautilus", "", 99), "a clock going backwards doesn't match");
    auto any = parseLaunch("1 2", 0);
    CHECK(any && matches(*any, "foot", "", 1), "no class: the next window takes it");

    Vec pos, size;
    startBox({800, 600}, 0.87, {40, 400}, {0, 0}, {1920, 1080}, pos, size);
    CHECK(std::abs(size.x - 696) < 1e-9 && std::abs(size.y - 522) < 1e-9, "starts at minPerc of its size");
    CHECK(pos.x == 0 && std::abs(pos.y - 139) < 1e-9, "centred on the point, kept on the screen");
    startBox({800, 600}, 0.0, {500, 500}, {0, 0}, {1920, 1080}, pos, size);
    CHECK(size.x == 5 && size.y == 5 && pos.x == 497.5 && pos.y == 497.5, "0 %: a 5 px dot at the point");
    startBox({800, 600}, 0.87, {1910, 1070}, {1920, 0}, {1280, 800}, pos, size);
    CHECK(pos.x == 1920 && pos.y == 278, "on a second monitor: kept on that one");
    startBox({3, 3}, 0.5, {10, 10}, {0, 0}, {100, 100}, pos, size);
    CHECK(size.x == 3 && size.y == 3, "a tiny window isn't made bigger");

    auto ic = parseIcons("layer=nexa-orbit org.gnome.Nautilus:38:120 foot:38:180.5 nexa-files:38:240");
    CHECK(ic && ic->layer == "nexa-orbit" && ic->at.size() == 3, "reads Orbit's icons");
    CHECK(ic && ic->at["foot"].y == 180.5, "...with their places");
    CHECK(ic && findIcon(*ic, "org.gnome.Nautilus", "") && findIcon(*ic, "org.gnome.Nautilus", "")->y == 120, "finds an icon by class");
    CHECK(ic && findIcon(*ic, "Nautilus", "") && findIcon(*ic, "nautilus", "")->y == 120, "...or by the last part, any case");
    CHECK(ic && findIcon(*ic, "", "nexa-files"), "...or by the initial class");
    CHECK(ic && !findIcon(*ic, "firefox", "firefox"), "no icon for an app that isn't in Orbit");
    auto empty = parseIcons("");
    CHECK(empty && empty->at.empty(), "an empty list: no icons (Orbit folded away)");
    CHECK(!parseIcons("foot:1:2"), "icons without their layer: refused");
    CHECK(!parseIcons("layer=x foot:1"), "a broken entry: refused");
    CHECK(!parseIcons("layer=x foot:a:2") && !parseIcons("layer=x :1:2") && !parseIcons("layer=x foot:nan:2"), "bad numbers or no class: refused");
    auto colon = parseIcons("layer=x my:app:5:6");
    CHECK(colon && colon->at.count("my:app") && colon->at["my:app"].x == 5, "a class with a colon in it");

    iconBox({800, 600}, {38, 120}, pos, size);
    CHECK(size.x == 40 && size.y == 30 && pos.x == 18 && pos.y == 105, "shrinks to 40 px, its own shape, on the icon");
    iconBox({20, 10}, {0, 0}, pos, size);
    CHECK(size.x == 20 && size.y == 10, "a window smaller than an icon isn't grown");

    std::printf("\n%d failure(s)\n", fails);
    return fails != 0;
}
