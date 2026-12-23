// nexa-hypr: NexaOS's Hyprland plugin (C++, as Hyprland plugins must be).
//
// Windows open from where they were launched: Orbit tells the plugin where
// the app's icon was clicked (the nexalaunchfrom dispatcher, launch.hpp),
// and the app's next window pops in from that point instead of from its
// own middle, with Hyprland's own curve and speed (windowsIn). Everything
// else about opening and closing stays Hyprland's.
//
// Safety: it refuses to load on a Hyprland it wasn't built for (the API
// hash), and does nothing if it can't find the one function it hooks
// (CDesktopAnimationManager::animationPopin). nexa-hypr-plugin loads it
// after start-up, and nexa-desktop turns it off for this Hyprland if the
// session ever ends with an error.
#include <src/Compositor.hpp>
#include <src/desktop/view/LayerSurface.hpp>
#include <src/desktop/view/Window.hpp>
#include <src/helpers/Monitor.hpp>
#include <src/plugins/PluginAPI.hpp>

#include <chrono>
#include <mutex>

#include "launch.hpp"

static HANDLE                        g_handle = nullptr;
static CFunctionHook*                g_popinHook = nullptr;
static std::optional<nexa::Launch>   g_pending;

using popinFn = void (*)(void*, PHLWINDOW, bool, float);

static double nowSeconds() {
    return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count();
}

static void hkPopin(void* self, PHLWINDOW w, bool close, float minPerc) {
    ((popinFn)g_popinHook->m_original)(self, w, close, minPerc);
    if (close || !w || !g_pending)
        return;
    if (!nexa::matches(*g_pending, w->m_class, w->m_initialClass, nowSeconds())) {
        if (nowSeconds() - g_pending->at > nexa::LAUNCH_TTL)
            g_pending.reset();
        return;
    }
    const auto point = g_pending->point;
    g_pending.reset();
    const auto mon = w->m_monitor.lock();
    const auto goalSize = w->m_realSize->goal();
    nexa::Vec  pos, size;
    nexa::startBox({goalSize.x, goalSize.y}, minPerc, point, mon ? nexa::Vec{mon->m_position.x, mon->m_position.y} : nexa::Vec{},
                   mon ? nexa::Vec{mon->m_size.x, mon->m_size.y} : nexa::Vec{}, pos, size);
    w->m_realSize->setValue(Vector2D{size.x, size.y});
    w->m_realPosition->setValue(Vector2D{pos.x, pos.y});
}

static SDispatchResult launchFrom(std::string args) {
    auto l = nexa::parseLaunch(args, nowSeconds());
    if (!l)
        return {.success = false, .error = "nexalaunchfrom: want X Y [layer=NAMESPACE] [class=CLASS]"};
    if (!l->layer.empty()) {
        bool found = false;
        for (const auto& ls : g_pCompositor->m_layers) {
            if (ls && ls->m_mapped && ls->m_namespace == l->layer) {
                l->point.x += ls->m_geometry.x;
                l->point.y += ls->m_geometry.y;
                found = true;
                break;
            }
        }
        if (!found)
            return {.success = false, .error = "nexalaunchfrom: no layer " + l->layer};
    }
    g_pending = l;
    return {};
}

APICALL EXPORT std::string PLUGIN_API_VERSION() {
    return HYPRLAND_API_VERSION;
}

APICALL EXPORT PLUGIN_DESCRIPTION_INFO PLUGIN_INIT(HANDLE handle) {
    g_handle = handle;
    const std::string HASH = __hyprland_api_get_hash(), CLIENT = __hyprland_api_get_client_hash();
    if (HASH != CLIENT) {
        HyprlandAPI::addNotification(g_handle, "[nexa-hypr] built for another Hyprland; not loaded", CHyprColor{1.0, 0.4, 0.3, 1.0}, 6000);
        throw std::runtime_error("[nexa-hypr] version mismatch");
    }

    auto fns = HyprlandAPI::findFunctionsByName(g_handle, "animationPopin");
    void* target = nullptr;
    int   found  = 0;
    for (const auto& f : fns) {
        if (f.demangled.find("CDesktopAnimationManager::animationPopin") != std::string::npos) {
            target = f.address;
            found++;
        }
    }
    if (found == 1) {
        g_popinHook = HyprlandAPI::createFunctionHook(g_handle, target, (void*)&hkPopin);
        if (g_popinHook && !g_popinHook->hook())
            g_popinHook = nullptr;
    }
    if (!g_popinHook) {
        // Not what this plugin was written against: change nothing.
        HyprlandAPI::addNotification(g_handle, "[nexa-hypr] can't find the pop-in animation; windows open as usual",
                                     CHyprColor{1.0, 0.7, 0.3, 1.0}, 6000);
        return {"nexa-hypr", "NexaOS: windows open from where they were launched (inactive)", "NexaOS", "1.0"};
    }
    HyprlandAPI::addDispatcherV2(g_handle, "nexalaunchfrom", launchFrom);
    return {"nexa-hypr", "NexaOS: windows open from where they were launched", "NexaOS", "1.0"};
}

APICALL EXPORT void PLUGIN_EXIT() {
    // Hyprland removes the plugin's hooks and dispatchers itself.
    g_pending.reset();
}
