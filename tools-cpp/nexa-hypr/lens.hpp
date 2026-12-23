// The lens: NexaOS's glass panels bend what's behind them near their
// edges, like thick glass (nexa-lens.so, lens.cpp). Each panel tells the
// plugin where its glass is, as polygons in its own (layer) coordinates:
//
//   hyprctl dispatch nexalens layer=nexa-orbit 8:3,38:-12,68:3,...;...
//
// shapes separated by ';', points "X,Y" separated by spaces or ',' pairs.
// No shapes (just layer=): no lens for that panel, plain blur.
//
// This header is the part without Hyprland: reading that message, and the
// shader's distance to the glass's edge done on the CPU, for the tests.
#pragma once

#include <algorithm>
#include <cmath>
#include <map>
#include <optional>
#include <sstream>
#include <string>
#include <vector>

namespace nexa::lens {

constexpr int MAX_SHAPES = 16;
constexpr int MAX_POINTS = 64;  // all shapes together (the shader's array)
constexpr int MAX_PER    = 8;

struct P {
    double x = 0, y = 0;
};
using Shape = std::vector<P>;

struct Panel {
    std::string        layer;
    std::vector<Shape> shapes;
};

inline std::optional<double> number(const std::string& s) {
    try {
        size_t used = 0;
        double v    = std::stod(s, &used);
        if (used != s.size() || !std::isfinite(v) || std::abs(v) > 1e5)
            return std::nullopt;
        return v;
    } catch (...) { return std::nullopt; }
}

// "layer=NS X,Y X,Y X,Y;X,Y ..." (spaces between points)
inline std::optional<Panel> parse(const std::string& args) {
    std::istringstream in(args);
    std::string        word;
    Panel              panel;
    Shape              cur;
    int                total = 0;
    auto               close = [&]() -> bool {
        if (cur.empty())
            return true;
        if (cur.size() < 3 || cur.size() > (size_t)MAX_PER || (int)panel.shapes.size() >= MAX_SHAPES)
            return false;
        total += (int)cur.size();
        if (total > MAX_POINTS)
            return false;
        panel.shapes.push_back(cur);
        cur.clear();
        return true;
    };
    while (in >> word) {
        if (word.starts_with("layer=")) {
            panel.layer = word.substr(6);
            continue;
        }
        // a word may end shapes: "x,y;" or be a lone ";"
        size_t start = 0;
        while (start <= word.size()) {
            const auto semi  = word.find(';', start);
            const auto piece = word.substr(start, semi == std::string::npos ? std::string::npos : semi - start);
            if (!piece.empty()) {
                const auto comma = piece.find(',');
                if (comma == std::string::npos)
                    return std::nullopt;
                auto x = number(piece.substr(0, comma)), y = number(piece.substr(comma + 1));
                if (!x || !y)
                    return std::nullopt;
                cur.push_back({*x, *y});
            }
            if (semi == std::string::npos)
                break;
            if (!close())
                return std::nullopt;
            start = semi + 1;
        }
    }
    if (!close() || panel.layer.empty())
        return std::nullopt;
    return panel;
}

// Signed distance from p to the glass (the union of the shapes): < 0
// inside. Also the way out (unit vector) at the nearest edge. The shader
// (lens-shader.hpp) does the same per pixel.
struct Edge {
    double d  = 1e9;
    P      out{0, -1};
};

inline Edge distance(const std::vector<Shape>& shapes, P p) {
    Edge best;
    bool any = false;
    for (const auto& s : shapes) {
        const size_t n = s.size();
        double       dmin = 1e18;
        P            near{};
        bool         inside = false;
        for (size_t i = 0, j = n - 1; i < n; j = i++) {
            const P a = s[j], b = s[i];
            const double ex = b.x - a.x, ey = b.y - a.y, wx = p.x - a.x, wy = p.y - a.y;
            const double len2 = ex * ex + ey * ey;
            const double t    = len2 > 0 ? std::clamp((wx * ex + wy * ey) / len2, 0.0, 1.0) : 0;
            const double cx = a.x + ex * t, cy = a.y + ey * t;
            const double dd = (p.x - cx) * (p.x - cx) + (p.y - cy) * (p.y - cy);
            if (dd < dmin)
                dmin = dd, near = {cx, cy};
            // crossing test (even-odd)
            if (((a.y > p.y) != (b.y > p.y)) && p.x < (b.x - a.x) * (p.y - a.y) / (b.y - a.y) + a.x)
                inside = !inside;
        }
        double d = std::sqrt(dmin) * (inside ? -1 : 1);
        if (!any || d < best.d) {
            any         = true;
            best.d      = d;
            double ox = p.x - near.x, oy = p.y - near.y, l = std::hypot(ox, oy);
            if (l > 1e-9)
                best.out = inside ? P{-ox / l, -oy / l} : P{ox / l, oy / l};
        }
    }
    return best;
}

// How far (px) a pixel's picture is pulled in from further inside: 0 in
// the flat middle, strength*width at the rim, rising as t².
inline double bend(double d, double width, double strength) {
    if (d >= 0)
        return 0;
    const double t = std::clamp(1.0 + d / std::max(1.0, width), 0.0, 1.0);
    return strength * width * t * t;
}

} // namespace nexa::lens
