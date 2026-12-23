// The lens's fragment shader (GLSL ES 3.00). It replaces Hyprland's
// draw of the blurred copy behind a panel: the same blurred picture, but
// near the edges of the panel's glass shapes it is pulled in from further
// inside (a thick-glass bend, a little more for red than blue), with a
// thin light along the rim. Outside the shapes (a panel's labels, say)
// it is Hyprland's plain blur. The vertex shader is Hyprland's own
// (TEXVERTSRC), so v_texcoord runs over the blurred picture as usual.
//
// lensPts: every shape's points in the panel's pixels (box: 0,0 at its
// top left); shape s is lensPts[lensStart[s] .. lensStart[s+1]).
#pragma once

namespace nexa::lens {

inline const char* FRAG = R"glsl(#version 300 es
precision highp float;
in vec2 v_texcoord;
uniform sampler2D tex;
uniform float alpha;
uniform vec2 lensUV0;
uniform vec2 lensUV1;
uniform vec2 lensBox;
uniform vec2 lensPts[64];
uniform int lensStart[17];
uniform int lensShapes;
uniform float lensWidth;
uniform float lensStrength;
uniform float lensRim;
layout(location = 0) out vec4 fragColor;

void main() {
    vec2 span = lensUV1 - lensUV0;
    vec2 q = (v_texcoord - lensUV0) / span;
    vec2 p = q * lensBox;
    // distance to the nearest glass edge (< 0 inside), and the way out there
    float best = 1e9;
    vec2 outDir = vec2(0.0, -1.0);
    for (int s = 0; s < lensShapes; s++) {
        int a0 = lensStart[s], a1 = lensStart[s + 1];
        float dmin = 1e18;
        vec2 nearP = p;
        bool inside = false;
        for (int i = a0; i < a1; i++) {
            vec2 a = lensPts[i == a0 ? a1 - 1 : i - 1];
            vec2 b = lensPts[i];
            vec2 e = b - a, w = p - a;
            float l2 = dot(e, e);
            float t = l2 > 0.0 ? clamp(dot(w, e) / l2, 0.0, 1.0) : 0.0;
            vec2 c = a + e * t;
            float dd = dot(p - c, p - c);
            if (dd < dmin) { dmin = dd; nearP = c; }
            if (((a.y > p.y) != (b.y > p.y)) && p.x < (b.x - a.x) * (p.y - a.y) / (b.y - a.y) + a.x) inside = !inside;
        }
        float d = sqrt(dmin) * (inside ? -1.0 : 1.0);
        if (d < best) {
            best = d;
            vec2 o = p - nearP;
            float l = length(o);
            if (l > 1e-4) outDir = inside ? -o / l : o / l;
        }
    }
    vec2 lo = min(lensUV0, lensUV1), hi = max(lensUV0, lensUV1);
    vec2 pxToUV = span / lensBox;
    vec3 c;
    if (best < 0.0) {
        float w = max(1.0, lensWidth);
        float t = clamp(1.0 + best / w, 0.0, 1.0);
        vec2 pull = -outDir * (lensStrength * w * t * t) * pxToUV;
        c.r = texture(tex, clamp(v_texcoord + pull * 1.00, lo, hi)).r;
        c.g = texture(tex, clamp(v_texcoord + pull * 0.93, lo, hi)).g;
        c.b = texture(tex, clamp(v_texcoord + pull * 0.86, lo, hi)).b;
        float rim = 1.0 - smoothstep(0.0, 1.6, -best);
        c += vec3(lensRim * rim);
    } else {
        c = texture(tex, v_texcoord).rgb;
    }
    fragColor = vec4(c, 1.0) * alpha;
}
)glsl";

} // namespace nexa::lens
