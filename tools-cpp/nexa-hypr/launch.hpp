// The launch-point logic of the nexa-hypr plugin, apart from Hyprland so
// launch-test can check it without a compositor.
//
// Orbit (or anything else that starts an app) says where the click was:
//   hyprctl dispatch nexalaunchfrom X Y [layer=NAMESPACE] [class=CLASS]
// X Y are in the layer surface's own coordinates when layer= is given (the
// plugin adds where that surface is), else in global layout coordinates.
// The next window of that app (any window, without class=) to open within
// a few seconds pops in from there instead of from its own middle.
#pragma once

#include <algorithm>
#include <cctype>
#include <cmath>
#include <optional>
#include <sstream>
#include <string>

namespace nexa {

struct Vec {
    double x = 0, y = 0;
};

struct Launch {
    Vec         point;        // where the click was (layer coordinates until resolved)
    std::string layer;        // the layer surface the point is in, or empty
    std::string cls;          // the app's window class (lowercase), or empty for any
    double      at = 0;       // when, in seconds (steady clock)
};

constexpr double LAUNCH_TTL = 8.0;  // an app slower than this to show a window pops in as usual

inline std::string lower(std::string s) {
    std::ranges::transform(s, s.begin(), [](unsigned char c) { return std::tolower(c); });
    return s;
}

// "X Y [layer=NS] [class=CLS]"; nothing on anything else (wrong numbers,
// unknown words), so a bad call can't move a window somewhere odd.
inline std::optional<Launch> parseLaunch(const std::string& args, double now) {
    std::istringstream in(args);
    std::string        xs, ys, word;
    if (!(in >> xs >> ys))
        return std::nullopt;
    Launch l;
    try {
        size_t used = 0;
        l.point.x   = std::stod(xs, &used);
        if (used != xs.size())
            return std::nullopt;
        l.point.y = std::stod(ys, &used);
        if (used != ys.size())
            return std::nullopt;
    } catch (...) { return std::nullopt; }
    if (!std::isfinite(l.point.x) || !std::isfinite(l.point.y) || std::abs(l.point.x) > 1e6 || std::abs(l.point.y) > 1e6)
        return std::nullopt;
    while (in >> word) {
        if (word.starts_with("layer="))
            l.layer = word.substr(6);
        else if (word.starts_with("class="))
            l.cls = lower(word.substr(6));
        else
            return std::nullopt;
    }
    l.at = now;
    return l;
}

// Does a window of this class take the launch point? Classes differ in how
// much they say ("org.gnome.Nautilus" for "nautilus"), so a match on the
// last dotted part counts too.
inline bool matches(const Launch& l, const std::string& windowClass, const std::string& initialClass, double now) {
    if (now - l.at > LAUNCH_TTL || now < l.at)
        return false;
    if (l.cls.empty())
        return true;
    for (const auto& c : {lower(windowClass), lower(initialClass)}) {
        if (c.empty())
            continue;
        if (c == l.cls)
            return true;
        const auto tail = [](const std::string& s) { return s.substr(s.find_last_of('.') + 1); };
        if (tail(c) == tail(l.cls))
            return true;
    }
    return false;
}

// Where a window starts popping in from: its size at minPerc of the final
// one (at least 5 px, as Hyprland's own pop-in), centred on the launch
// point, kept on the monitor (monPos, monSize).
inline void startBox(Vec goalSize, double minPerc, Vec point, Vec monPos, Vec monSize, Vec& pos, Vec& size) {
    size.x = std::clamp(goalSize.x * minPerc, std::min(5.0, goalSize.x), std::max(5.0, goalSize.x));
    size.y = std::clamp(goalSize.y * minPerc, std::min(5.0, goalSize.y), std::max(5.0, goalSize.y));
    pos.x  = point.x - size.x / 2;
    pos.y  = point.y - size.y / 2;
    if (monSize.x > 0 && monSize.y > 0) {
        pos.x = std::clamp(pos.x, monPos.x, std::max(monPos.x, monPos.x + monSize.x - size.x));
        pos.y = std::clamp(pos.y, monPos.y, std::max(monPos.y, monPos.y + monSize.y - size.y));
    }
}

} // namespace nexa
