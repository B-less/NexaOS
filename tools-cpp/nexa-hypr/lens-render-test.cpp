// Runs the lens shader (lens-shader.hpp) for real, in Mesa's software
// OpenGL ES (EGL, no display), and checks its pixels against the CPU's
// sums (lens.hpp): untouched in the flat middle and outside the glass,
// pulled in by bend() near the edges. Writes the picture (PPM) to argv[1].
// Hyprland's own vertex shader (tex300.vert) is copied here.
#include <EGL/egl.h>
#include <EGL/eglext.h>
#include <GLES3/gl3.h>

#include <cmath>
#include <cstdio>
#include <cstdlib>
#include <vector>

#include "lens-shader.hpp"
#include "lens.hpp"

using namespace nexa::lens;

static int fails = 0;
#define CHECK(c, ...) do { if (c) std::printf("PASS "), std::printf(__VA_ARGS__), std::printf("\n"); else std::printf("FAIL "), std::printf(__VA_ARGS__), std::printf("\n"), fails++; } while (0)

static const char* VERT = R"glsl(#version 300 es
uniform mat3 proj;
in vec2 pos;
in vec2 texcoord;
out vec2 v_texcoord;
void main() {
    gl_Position = vec4(proj * vec3(pos, 1.0), 1.0);
    v_texcoord = texcoord;
})glsl";

constexpr int W = 160, H = 420;

// the background: smooth, so a sample anywhere is known exactly
static double bg(int c, double x, double y) {
    const double f[3] = {0.11, 0.07, 0.05};
    return 0.5 + 0.45 * std::sin(f[c] * x + (c == 1 ? 0.07 * y : 0.13 * y * (c == 2 ? 0.5 : 1)));
}

static GLuint compile(GLenum kind, const char* src) {
    GLuint s = glCreateShader(kind);
    glShaderSource(s, 1, &src, nullptr);
    glCompileShader(s);
    GLint ok = 0;
    glGetShaderiv(s, GL_COMPILE_STATUS, &ok);
    if (!ok) {
        char log[4096];
        glGetShaderInfoLog(s, sizeof log, nullptr, log);
        std::printf("shader: %s\n", log);
        return 0;
    }
    return s;
}

int main(int argc, char** argv) {
    auto getDisplay = (PFNEGLGETPLATFORMDISPLAYEXTPROC)eglGetProcAddress("eglGetPlatformDisplayEXT");
    EGLDisplay dpy  = getDisplay ? getDisplay(EGL_PLATFORM_SURFACELESS_MESA, EGL_DEFAULT_DISPLAY, nullptr) : EGL_NO_DISPLAY;
    if (dpy == EGL_NO_DISPLAY || !eglInitialize(dpy, nullptr, nullptr)) {
        std::printf("FAIL no EGL display\n");
        return 1;
    }
    eglBindAPI(EGL_OPENGL_ES_API);
    const EGLint cfgAttr[] = {EGL_RENDERABLE_TYPE, EGL_OPENGL_ES3_BIT, EGL_NONE};
    EGLConfig    cfg;
    EGLint       ncfg = 0;
    eglChooseConfig(dpy, cfgAttr, &cfg, 1, &ncfg);
    const EGLint ctxAttr[] = {EGL_CONTEXT_MAJOR_VERSION, 3, EGL_NONE};
    EGLContext   ctx       = eglCreateContext(dpy, ncfg ? cfg : nullptr, EGL_NO_CONTEXT, ctxAttr);
    if (ctx == EGL_NO_CONTEXT || !eglMakeCurrent(dpy, EGL_NO_SURFACE, EGL_NO_SURFACE, ctx)) {
        std::printf("FAIL no GLES 3 context\n");
        return 1;
    }
    std::printf("INFO %s, %s\n", glGetString(GL_RENDERER), glGetString(GL_VERSION));

    GLuint vs = compile(GL_VERTEX_SHADER, VERT), fs = compile(GL_FRAGMENT_SHADER, FRAG);
    CHECK(vs && fs, "the lens shader compiles (GLSL ES 3.00)");
    if (!vs || !fs)
        return 1;
    GLuint prog = glCreateProgram();
    glAttachShader(prog, vs);
    glAttachShader(prog, fs);
    glBindAttribLocation(prog, 0, "pos");
    glBindAttribLocation(prog, 1, "texcoord");
    glLinkProgram(prog);
    GLint linked = 0;
    glGetProgramiv(prog, GL_LINK_STATUS, &linked);
    CHECK(linked, "...and links with Hyprland's vertex shader");
    glUseProgram(prog);

    // the background texture, and the picture to draw into
    std::vector<unsigned char> px(W * H * 4);
    for (int y = 0; y < H; y++)
        for (int x = 0; x < W; x++)
            for (int c = 0; c < 3; c++)
                px[(y * W + x) * 4 + c] = (unsigned char)std::lround(255 * bg(c, x + 0.5, y + 0.5)), px[(y * W + x) * 4 + 3] = 255;
    GLuint tex[2];
    glGenTextures(2, tex);
    glBindTexture(GL_TEXTURE_2D, tex[0]);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, W, H, 0, GL_RGBA, GL_UNSIGNED_BYTE, px.data());
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MIN_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_S, GL_CLAMP_TO_EDGE);
    glTexParameteri(GL_TEXTURE_2D, GL_TEXTURE_WRAP_T, GL_CLAMP_TO_EDGE);
    glBindTexture(GL_TEXTURE_2D, tex[1]);
    glTexImage2D(GL_TEXTURE_2D, 0, GL_RGBA8, W, H, 0, GL_RGBA, GL_UNSIGNED_BYTE, nullptr);
    GLuint fb;
    glGenFramebuffers(1, &fb);
    glBindFramebuffer(GL_FRAMEBUFFER, fb);
    glFramebufferTexture2D(GL_FRAMEBUFFER, GL_COLOR_ATTACHMENT0, GL_TEXTURE_2D, tex[1], 0);
    glViewport(0, 0, W, H);

    // a quad over the whole picture; uv = the whole background (row 0 = top)
    const float verts[] = {0, 0, 0, 0, 0, 1, 0, 1, 1, 0, 1, 0, 1, 1, 1, 1};
    GLuint vbo, vao;
    glGenVertexArrays(1, &vao);
    glBindVertexArray(vao);
    glGenBuffers(1, &vbo);
    glBindBuffer(GL_ARRAY_BUFFER, vbo);
    glBufferData(GL_ARRAY_BUFFER, sizeof verts, verts, GL_STATIC_DRAW);
    glEnableVertexAttribArray(0);
    glVertexAttribPointer(0, 2, GL_FLOAT, GL_FALSE, 16, (void*)0);
    glEnableVertexAttribArray(1);
    glVertexAttribPointer(1, 2, GL_FLOAT, GL_FALSE, 16, (void*)8);
    // pos 0..1 -> clip -1..1, y down to up: rows of the result stay top first
    const float proj[9] = {2, 0, 0, 0, 2, 0, -1, -1, 1};
    glUniformMatrix3fv(glGetUniformLocation(prog, "proj"), 1, GL_FALSE, proj);
    glUniform1i(glGetUniformLocation(prog, "tex"), 0);
    glUniform1f(glGetUniformLocation(prog, "alpha"), 1);
    glUniform2f(glGetUniformLocation(prog, "lensUV0"), 0, 0);
    glUniform2f(glGetUniformLocation(prog, "lensUV1"), 1, 1);
    glUniform2f(glGetUniformLocation(prog, "lensBox"), W, H);

    // Orbit's rail: a tall hexagon, pointed top and bottom (nexa-orbit's rail_path)
    const double x0 = 20, rw = 100, y0 = 20, rh = 380, pt = 30;
    auto         panel = parse("layer=nexa-orbit 70,20 120,50 120,370 70,400 20,370 20,50;");
    CHECK(panel && panel->shapes.size() == 1 && panel->shapes[0].size() == 6, "Orbit's rail as the plugin reads it");
    (void)x0, (void)rw, (void)y0, (void)rh, (void)pt;
    std::vector<float> pts;
    for (auto& p : panel->shapes[0])
        pts.push_back((float)p.x), pts.push_back((float)p.y);
    const int start[2] = {0, 6};
    glUniform2fv(glGetUniformLocation(prog, "lensPts"), 6, pts.data());
    glUniform1iv(glGetUniformLocation(prog, "lensStart"), 2, start);
    glUniform1i(glGetUniformLocation(prog, "lensShapes"), 1);
    const double width = 14, strength = 0.6;
    glUniform1f(glGetUniformLocation(prog, "lensWidth"), (float)width);
    glUniform1f(glGetUniformLocation(prog, "lensStrength"), (float)strength);

    auto draw = [&](float rim, std::vector<unsigned char>& out) {
        glUniform1f(glGetUniformLocation(prog, "lensRim"), rim);
        glActiveTexture(GL_TEXTURE0);
        glBindTexture(GL_TEXTURE_2D, tex[0]);
        glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
        out.resize(W * H * 4);
        glReadPixels(0, 0, W, H, GL_RGBA, GL_UNSIGNED_BYTE, out.data());
    };
    std::vector<unsigned char> got;
    draw(0, got);
    CHECK(glGetError() == GL_NO_ERROR, "drawn without a GL error");
    // glReadPixels row 0 = the bottom of the framebuffer; our proj puts pos y=0 at clip -1 (bottom),
    // and pos y=0 carries uv v=0 (the background's row 0): so row r of the read = background row r.
    auto at = [&](int x, int y, int c) { return got[(y * W + x) * 4 + c] / 255.0; };

    // where the CPU says each pixel's picture comes from
    int    checked = 0, bad = 0;
    double worst   = 0;
    for (int y = 2; y < H - 2; y += 7)
        for (int x = 2; x < W - 2; x += 5) {
            const P    p{x + 0.5, y + 0.5};
            const Edge e = distance(panel->shapes, p);
            if (std::abs(e.d) < 0.5)
                continue;  // on the edge itself: float or double may call it either side
            const double b = bend(e.d, width, strength);
            for (int c = 0; c < 3; c++) {
                const double k  = c == 0 ? 1.0 : c == 1 ? 0.93 : 0.86;
                double       sx = std::clamp(p.x - e.out.x * b * k, 0.5, W - 0.5), sy = std::clamp(p.y - e.out.y * b * k, 0.5, H - 0.5);
                const double want = bg(c, sx, sy), diff = std::abs(at(x, y, c) - want);
                worst = std::max(worst, diff);
                if (diff > 0.02 && bad < 12)
                    std::printf("  off at %d,%d c%d: got %.3f want %.3f (d %.2f, out %.2f,%.2f, bend %.2f)\n", x, y, c, at(x, y, c), want, e.d, e.out.x, e.out.y, b);
                bad += diff > 0.02;
                checked++;
            }
        }
    CHECK(bad == 0, "every pixel comes from where the CPU says (%d samples, worst %.3f)", checked, worst);

    // the flat middle and the outside: the plain picture
    auto same = [&](int x, int y) {
        double d = 0;
        for (int c = 0; c < 3; c++)
            d = std::max(d, std::abs(at(x, y, c) - bg(c, x + 0.5, y + 0.5)));
        return d < 0.012;
    };
    CHECK(same(70, 210) && same(60, 150), "the middle of the glass: not bent");
    CHECK(same(5, 210) && same(140, 100) && same(70, 8), "outside the glass: Hyprland's plain blur");
    // just inside the rim: bent
    auto moved = [&](int x, int y) {
        double d = 0;
        for (int c = 0; c < 3; c++)
            d = std::max(d, std::abs(at(x, y, c) - bg(c, x + 0.5, y + 0.5)));
        return d;
    };
    CHECK(moved(22, 210) > 0.05 && moved(117, 210) > 0.05, "just inside the side edges: bent (%.2f, %.2f)", moved(22, 210), moved(117, 210));
    const double dr = std::abs(at(22, 210, 0) - at(22, 210, 2)), dplain = std::abs(bg(0, 22.5, 210.5) - bg(2, 22.5, 210.5));
    (void)dr, (void)dplain;

    // the rim light, for the picture
    draw(0.16f, got);
    double rimGain = at(20, 210, 0) + at(20, 210, 1) + at(20, 210, 2) - (at(24, 210, 0) + at(24, 210, 1) + at(24, 210, 2));
    std::printf("INFO rim brighter by %.2f\n", rimGain);
    if (argc > 1) {
        // the picture, and the plain blur beside it
        FILE* f = std::fopen(argv[1], "wb");
        if (f) {
            std::fprintf(f, "P6\n%d %d\n255\n", W * 2 + 10, H);
            for (int y = 0; y < H; y++) {
                for (int x = 0; x < W; x++)
                    for (int c = 0; c < 3; c++)
                        std::fputc(px[(y * W + x) * 4 + c], f);
                for (int x = 0; x < 10; x++)
                    std::fputs("\x10\x10\x10", f);
                for (int x = 0; x < W; x++)
                    for (int c = 0; c < 3; c++)
                        std::fputc(got[(y * W + x) * 4 + c], f);
            }
            std::fclose(f);
        }
    }
    std::printf("\n%d failure(s)\n", fails);
    return fails != 0;
}
