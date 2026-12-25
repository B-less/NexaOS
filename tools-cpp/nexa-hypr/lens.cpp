// nexa-lens: NexaOS's glass panels (Orbit, Deck) bend what's behind them
// near their edges, like thick glass, on Hyprland. lens.hpp says how the
// panels tell it where their glass is (the nexalens dispatcher);
// lens-shader.hpp is the shader.
//
// How: Hyprland draws a blurred panel in renderTextureWithBlurInternal:
// the blurred copy of what's behind it (renderTextureInternal with the
// blur's texture, inside the panel's stencil and damage), then the panel.
// For a panel that sent its shapes, that one blurred-copy draw is made with
// the lens shader instead; everything else (the blur itself, the stencil
// from ignore_alpha, the damage, the panel on top) stays Hyprland's.
//
// A separate plugin from nexa-hypr.so, so a fault here can't take the
// window animations down with it, and each can be used without the other
// (nexa-hypr-plugin loads them). If the shader doesn't build on this GPU, it says so once
// and Hyprland's plain blur is used.
#include <dlfcn.h>

#include <src/Compositor.hpp>
#include <src/desktop/view/LayerSurface.hpp>
#include <src/helpers/Monitor.hpp>
#include <src/plugins/PluginAPI.hpp>
#include <src/render/OpenGL.hpp>
#include <src/render/Renderer.hpp>
#include <src/render/Shader.hpp>
#include <src/render/Texture.hpp>

#include <map>
#include <string>
#include <vector>

#include "lens-shader.hpp"
#include "lens.hpp"

// m_monitorTransformEnabled is private; reading it through a member
// pointer made by an explicit instantiation is allowed C++.
template <typename Tag, typename Tag::type M>
struct Steal {
    friend typename Tag::type steal(Tag) { return M; }
};
struct MonTransformTag {
    using type = bool CHyprOpenGLImpl::*;
    friend type steal(MonTransformTag);
};
template struct Steal<MonTransformTag, &CHyprOpenGLImpl::m_monitorTransformEnabled>;

static HANDLE         g_handle    = nullptr;
static CFunctionHook* g_blurHook  = nullptr;
static CFunctionHook* g_texHook   = nullptr;
static std::map<std::string, nexa::lens::Panel> g_panels;

// set while Hyprland draws a lens panel's blur: the next draw that isn't
// the panel itself is the blurred copy
static const nexa::lens::Panel* g_armed      = nullptr;
static CTexture*                g_armedPanel = nullptr;
static Vector2D                 g_armedScale;

static SP<CShader> g_shader;
static bool        g_failed = false;
static GLint       g_loc[10];
enum { L_UV0, L_UV1, L_BOX, L_PTS, L_START, L_SHAPES, L_WIDTH, L_STRENGTH, L_RIM };

constexpr float LENS_WIDTH    = 14.F;  // px (logical) from the edge in which the glass bends
constexpr float LENS_STRENGTH = 0.6F;  // at the rim: pulled in by 0.6 × the width
constexpr float LENS_RIM      = 0.10F; // the light along the rim

using blurFn = void (*)(void*, SP<CTexture>, const CBox&, const CHyprOpenGLImpl::STextureRenderData&);
using texFn  = void (*)(void*, SP<CTexture>, const CBox&, const CHyprOpenGLImpl::STextureRenderData&);

static bool buildShader() {
    if (g_shader)
        return true;
    if (g_failed)
        return false;
    auto shader = makeShared<CShader>();
    if (!shader->createProgram(g_pHyprOpenGL->m_shaders->TEXVERTSRC, nexa::lens::FRAG, true, true)) {
        g_failed = true;
        HyprlandAPI::addNotification(g_handle, "[nexa-lens] The glass lens didn't build on this graphics card; plain blur instead", CHyprColor{1.0, 0.7, 0.3, 1.0},
                                     8000);
        return false;
    }
    const char* names[] = {"lensUV0", "lensUV1", "lensBox", "lensPts", "lensStart", "lensShapes", "lensWidth", "lensStrength", "lensRim"};
    for (int i = 0; i <= L_RIM; i++)
        g_loc[i] = glGetUniformLocation(shader->program(), names[i]);
    g_shader = shader;
    return true;
}

// The blurred copy, through the lens. Mirrors renderTextureInternal's
// geometry (projection, custom UVs, damage and clip, scissor).
static bool drawLens(SP<CTexture> tex, const CBox& box, const CHyprOpenGLImpl::STextureRenderData& data) {
    auto* gl = g_pHyprOpenGL.get();
    auto& rd = gl->m_renderData;
    if (!rd.pMonitor || !data.damage || data.damage->empty() || !buildShader())
        return false;

    CBox newBox = box;
    rd.renderModif.applyToBox(newBox);
    const auto MONITOR_INVERTED = Math::wlTransformToHyprutils(Math::invertTransform(rd.pMonitor->m_transform));
    auto       TRANSFORM        = tex->m_transform;
    if (gl->*steal(MonTransformTag{}))
        TRANSFORM = Math::composeTransform(MONITOR_INVERTED, TRANSFORM);
    Mat3x3 matrix   = rd.monitorProjection.projectBox(newBox, TRANSFORM, newBox.rot);
    Mat3x3 glMatrix = rd.projection.copy().multiply(matrix);

    glActiveTexture(GL_TEXTURE0);
    tex->bind();
    tex->setTexParameter(GL_TEXTURE_WRAP_S, data.wrapX);
    tex->setTexParameter(GL_TEXTURE_WRAP_T, data.wrapY);
    tex->setTexParameter(GL_TEXTURE_MAG_FILTER, GL_LINEAR);
    tex->setTexParameter(GL_TEXTURE_MIN_FILTER, GL_LINEAR);

    auto shader = gl->useShader(g_shader).lock();
    if (!shader)
        return false;
    shader->setUniformMatrix3fv(SHADER_PROJ, 1, GL_TRUE, glMatrix.getMatrix());
    shader->setUniformInt(SHADER_TEX, 0);
    shader->setUniformFloat(SHADER_ALPHA, std::clamp(data.a, 0.F, 1.F));

    Vector2D uv0{0, 0}, uv1{1, 1};
    if (data.allowCustomUV && rd.primarySurfaceUVTopLeft != Vector2D(-1, -1))
        uv0 = rd.primarySurfaceUVTopLeft, uv1 = rd.primarySurfaceUVBottomRight;
    glUniform2f(g_loc[L_UV0], uv0.x, uv0.y);
    glUniform2f(g_loc[L_UV1], uv1.x, uv1.y);
    glUniform2f(g_loc[L_BOX], box.width, box.height);

    // the panel's shapes, in the box's pixels
    std::vector<float> pts;
    std::vector<GLint> start{0};
    for (const auto& s : g_armed->shapes) {
        for (const auto& p : s)
            pts.push_back((float)(p.x * g_armedScale.x)), pts.push_back((float)(p.y * g_armedScale.y));
        start.push_back((GLint)(pts.size() / 2));
    }
    if (!pts.empty())
        glUniform2fv(g_loc[L_PTS], (GLsizei)(pts.size() / 2), pts.data());
    glUniform1iv(g_loc[L_START], (GLsizei)start.size(), start.data());
    glUniform1i(g_loc[L_SHAPES], (GLint)g_armed->shapes.size());
    const float scale = (float)std::max(0.25, (g_armedScale.x + g_armedScale.y) / 2);
    glUniform1f(g_loc[L_WIDTH], LENS_WIDTH * scale);
    glUniform1f(g_loc[L_STRENGTH], LENS_STRENGTH);
    glUniform1f(g_loc[L_RIM], LENS_RIM);

    glBindVertexArray(shader->getUniformLocation(SHADER_SHADER_VAO));
    glBindBuffer(GL_ARRAY_BUFFER, shader->getUniformLocation(SHADER_SHADER_VBO));
    glBufferData(GL_ARRAY_BUFFER, sizeof(fullVerts), nullptr, GL_DYNAMIC_DRAW);
    auto verts = fullVerts;
    verts[0].u = uv0.x, verts[0].v = uv0.y;
    verts[1].u = uv0.x, verts[1].v = uv1.y;
    verts[2].u = uv1.x, verts[2].v = uv0.y;
    verts[3].u = uv1.x, verts[3].v = uv1.y;
    glBufferSubData(GL_ARRAY_BUFFER, 0, sizeof(verts), verts.data());

    auto drawIn = [gl, &rd](const CRegion& region) {
        region.forEachRect([gl, &rd](const auto& RECT) {
            gl->scissor(&RECT, rd.transformDamage);
            glDrawArrays(GL_TRIANGLE_STRIP, 0, 4);
        });
    };
    if (!rd.clipBox.empty() || !rd.clipRegion.empty()) {
        CRegion clip = rd.clipBox;
        if (!rd.clipRegion.empty()) {
            if (rd.clipBox.empty())
                clip = rd.clipRegion;
            else
                clip.intersect(rd.clipRegion);
        }
        if (!clip.empty())
            drawIn(clip);
    } else
        drawIn(*data.damage);

    glBindVertexArray(0);
    glBindBuffer(GL_ARRAY_BUFFER, 0);
    tex->unbind();
    return true;
}

static void hkBlur(void* self, SP<CTexture> tex, const CBox& box, const CHyprOpenGLImpl::STextureRenderData& data) {
    const auto orig = (blurFn)g_blurHook->m_original;
    const auto ls   = g_pHyprOpenGL->m_renderData.currentLS.lock();
    if (!ls || g_failed || g_panels.empty())
        return orig(self, tex, box, data);
    auto it = g_panels.find(ls->m_namespace);
    if (it == g_panels.end() || it->second.shapes.empty())
        return orig(self, tex, box, data);
    const auto size = ls->m_realSize->value();
    if (size.x < 1 || size.y < 1)
        return orig(self, tex, box, data);
    g_armed      = &it->second;
    g_armedPanel = tex.get();
    g_armedScale = {box.width / size.x, box.height / size.y};
    orig(self, tex, box, data);
    g_armed      = nullptr;
    g_armedPanel = nullptr;
}

static void hkTex(void* self, SP<CTexture> tex, const CBox& box, const CHyprOpenGLImpl::STextureRenderData& data) {
    const auto orig = (texFn)g_texHook->m_original;
    // the panel itself (its stencil pass and the panel on top) goes through as usual
    if (!g_armed || !tex || tex.get() == g_armedPanel)
        return orig(self, tex, box, data);
    const auto* panel = g_armed;
    g_armed           = nullptr;  // once: this is the blurred copy
    if (!drawLens(tex, box, data))
        orig(self, tex, box, data);
    g_armed = panel;
}

// layer=NS SHAPES: see lens.hpp
static SDispatchResult setLens(std::string args) {
    auto panel = nexa::lens::parse(args);
    if (!panel)
        return {.success = false, .error = "nexalens: want layer=NAMESPACE X,Y X,Y X,Y; ..."};
    const std::string layer = panel->layer;
    if (panel->shapes.empty())
        g_panels.erase(layer);
    else
        g_panels[layer] = std::move(*panel);
    // the panel is drawn again, with or without its lens
    for (const auto& ls : g_pCompositor->m_layers)
        if (ls && ls->m_mapped && ls->m_namespace == layer)
            g_pHyprRenderer->damageBox(ls->m_geometry);
    return {};
}

// By symbol, from Hyprland itself: HyprlandAPI::findFunctionsByName runs `nm`,
// which NexaOS doesn't ship. Null when this Hyprland has no such function.
static void* findOne(const char* symbol) {
    return dlsym(RTLD_DEFAULT, symbol);
}

APICALL EXPORT std::string PLUGIN_API_VERSION() {
    return HYPRLAND_API_VERSION;
}

APICALL EXPORT PLUGIN_DESCRIPTION_INFO PLUGIN_INIT(HANDLE handle) {
    g_handle = handle;
    if (std::string(__hyprland_api_get_hash()) != __hyprland_api_get_client_hash()) {  // the text, not the addresses
        HyprlandAPI::addNotification(handle, "[nexa-lens] Built for another Hyprland: not loaded", CHyprColor{1.0, 0.4, 0.4, 1.0}, 6000);
        throw std::runtime_error("nexa-lens: version mismatch");
    }
    void* blur = findOne("_ZN15CHyprOpenGLImpl29renderTextureWithBlurInternalEN9Hyprutils6Memory14CSharedPointerI8CTextureEERKNS0_4Math4CBoxERKNS_18STextureRenderDataE");
    void* tex  = findOne("_ZN15CHyprOpenGLImpl21renderTextureInternalEN9Hyprutils6Memory14CSharedPointerI8CTextureEERKNS0_4Math4CBoxERKNS_18STextureRenderDataE");
    if (blur && tex) {
        g_texHook  = HyprlandAPI::createFunctionHook(handle, tex, (void*)&hkTex);
        g_blurHook = HyprlandAPI::createFunctionHook(handle, blur, (void*)&hkBlur);
        // the inner one first: until both are in, nothing is armed
        if (!g_texHook || !g_texHook->hook() || !g_blurHook || !g_blurHook->hook()) {
            if (g_blurHook)
                g_blurHook->unhook();
            if (g_texHook)
                g_texHook->unhook();
            g_blurHook = g_texHook = nullptr;
        }
    }
    if (!g_blurHook) {
        HyprlandAPI::addNotification(handle, "[nexa-lens] This Hyprland draws blur differently: the lens is off", CHyprColor{1.0, 0.7, 0.3, 1.0}, 6000);
        return {"nexa-lens", "NexaOS: glass that bends at its edges (inactive)", "NexaOS", "1.0"};
    }
    HyprlandAPI::addDispatcherV2(handle, "nexalens", setLens);
    return {"nexa-lens", "NexaOS: glass panels that bend what's behind them at their edges", "NexaOS", "1.0"};
}

APICALL EXPORT void PLUGIN_EXIT() {
    g_armed = nullptr;
    g_panels.clear();
    g_shader.reset();  // Hyprland's GL context is still current here
}
