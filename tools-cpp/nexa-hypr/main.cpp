// nexa-hypr: NexaOS's Hyprland plugin (C++, as Hyprland plugins must be).
//
// Windows open from where they were launched: Orbit tells the plugin where
// the app's icon was clicked (the nexalaunchfrom dispatcher, launch.hpp),
// and the app's next window pops in from that point instead of from its
// own middle, with Hyprland's own curve and speed (windowsIn).
//
// Orbit also keeps the plugin told where each app's icon is (nexaicons):
// minimising a window (movetoworkspacesilent special:minimized, from any
// app's title bar) shrinks it into its icon first; bringing it back grows
// it out of the icon; closing an app's last window shrinks it toward the
// icon. Apps without an Orbit icon, and Orbit folded away, keep
// Hyprland's own animations.
//
// Safety: it refuses to load on a Hyprland it wasn't built for (the API
// hash), and does nothing if it can't find the one function it hooks
// (CDesktopAnimationManager::animationPopin). nexa-hypr-plugin loads it
// after start-up, and nexa-desktop turns it off for this Hyprland if the
// session ever ends with an error.
#include <src/Compositor.hpp>
#include <src/config/ConfigManager.hpp>
#include <src/desktop/Workspace.hpp>
#include <src/desktop/state/FocusState.hpp>
#include <src/managers/eventLoop/EventLoopManager.hpp>
#include <src/managers/eventLoop/EventLoopTimer.hpp>
#include <src/desktop/view/LayerSurface.hpp>
#include <src/desktop/view/Window.hpp>
#include <src/helpers/Monitor.hpp>
#include <src/plugins/PluginAPI.hpp>

#include <chrono>
#include <mutex>

#include "launch.hpp"

static HANDLE                        g_handle = nullptr;
static CFunctionHook*                g_popinHook = nullptr;
static CFunctionHook*                g_moveHook  = nullptr;
static std::optional<nexa::Launch>   g_pending;
static nexa::Icons                   g_icons;

static const std::string MINIMIZED = "special:minimized";  // NexaOS's minimised windows (compositor.py)
constexpr auto           SHRINK    = std::chrono::milliseconds(260);  // a little over windowsOut (2.4 ds)

// Windows on their way into an icon: put back where they were once they
// are out of sight, or straight away if brought back first.
struct Shrinking {
    PHLWINDOWREF         w;
    Vector2D             pos, size;
    SP<CEventLoopTimer>  timer;
};
static std::vector<Shrinking> g_shrinking;

using popinFn = void (*)(void*, PHLWINDOW, bool, float);
using moveFn  = SDispatchResult (*)(std::string);

// The window's Orbit icon, on the screen (layout coordinates), if it has one.
static std::optional<Vector2D> iconFor(const PHLWINDOW& w) {
    if (g_icons.at.empty())
        return std::nullopt;
    auto at = nexa::findIcon(g_icons, w->m_class, w->m_initialClass);
    if (!at)
        return std::nullopt;
    for (const auto& ls : g_pCompositor->m_layers)
        if (ls && ls->m_mapped && ls->m_namespace == g_icons.layer)
            return Vector2D{ls->m_geometry.x + at->x, ls->m_geometry.y + at->y};
    return std::nullopt;
}

static bool lastOfItsApp(const PHLWINDOW& w) {
    const auto cls = nexa::lower(w->m_class);
    for (const auto& o : g_pCompositor->m_windows)
        if (o && o != w && o->m_isMapped && !o->m_fadingOut && nexa::lower(o->m_class) == cls)
            return false;
    return true;
}

static void shrinkInto(const PHLWINDOW& w, Vector2D icon, bool fade) {
    nexa::Vec pos, size;
    const auto goal = w->m_realSize->goal();
    nexa::iconBox({goal.x, goal.y}, {icon.x, icon.y}, pos, size);
    w->m_realPosition->setConfig(g_pConfigManager->getAnimationPropertyConfig("windowsOut"));
    w->m_realSize->setConfig(g_pConfigManager->getAnimationPropertyConfig("windowsOut"));
    *w->m_realSize     = Vector2D{size.x, size.y};
    *w->m_realPosition = Vector2D{pos.x, pos.y};
    if (fade) {
        w->m_alpha->setConfig(g_pConfigManager->getAnimationPropertyConfig("fadeOut"));
        *w->m_alpha = 0.F;
    }
}

static void growFrom(const PHLWINDOW& w, Vector2D icon) {
    nexa::Vec  pos, size;
    const auto goal = w->m_realSize->goal();
    nexa::iconBox({goal.x, goal.y}, {icon.x, icon.y}, pos, size);
    w->m_realPosition->setConfig(g_pConfigManager->getAnimationPropertyConfig("windowsIn"));
    w->m_realSize->setConfig(g_pConfigManager->getAnimationPropertyConfig("windowsIn"));
    w->m_alpha->setConfig(g_pConfigManager->getAnimationPropertyConfig("fadeIn"));
    // setValue starts each from here toward its goal (where the window is)
    w->m_realSize->setValue(Vector2D{size.x, size.y});
    w->m_realPosition->setValue(Vector2D{pos.x, pos.y});
    w->m_alpha->setValue(0.F);
    *w->m_alpha = 1.F;
}

static void forgetShrinking(const PHLWINDOW& w, bool putBack) {
    for (auto it = g_shrinking.begin(); it != g_shrinking.end(); ++it) {
        if (it->w.lock() != w)
            continue;
        if (it->timer)
            it->timer->cancel();
        if (putBack) {  // brought back mid-way: back to where it was
            *w->m_realSize     = it->size;
            *w->m_realPosition = it->pos;
            *w->m_alpha        = 1.F;
        }
        g_shrinking.erase(it);
        return;
    }
}

static SDispatchResult hkMoveSilent(std::string args) {
    const auto orig = (moveFn)g_moveHook->m_original;
    PHLWINDOW  w;
    std::string ws = args;
    if (args.contains(',')) {
        w  = g_pCompositor->getWindowByRegex(args.substr(args.find_last_of(',') + 1));
        ws = args.substr(0, args.find_last_of(','));
    } else
        w = Desktop::focusState()->window();
    if (!w || !w->m_isMapped || !w->m_realPosition->enabled())  // Reduce motion: animations are off
        return orig(args);
    const bool minimised = w->m_workspace && w->m_workspace->m_name == MINIMIZED;
    if (ws != MINIMIZED) {
        forgetShrinking(w, true);
        if (!minimised)
            return orig(args);
        auto r = orig(args);  // back on a workspace you can see:
        if (r.success && w->m_workspace && w->m_workspace->m_name != MINIMIZED)
            if (auto icon = iconFor(w))
                growFrom(w, *icon);  // out of its icon
        return r;
    }
    if (minimised)
        return orig(args);
    for (const auto& s : g_shrinking)
        if (s.w.lock() == w)
            return {};  // already on its way
    auto icon = iconFor(w);
    if (!icon)
        return orig(args);
    Shrinking s{.w = w, .pos = w->m_realPosition->goal(), .size = w->m_realSize->goal()};
    shrinkInto(w, *icon, true);
    // Then the real move, once it's out of sight; and back to its own place
    // and look, for when it comes back.
    // This window, even if the focus has moved on by then.
    const auto moveArgs = std::format("{},address:0x{:x}", ws, rc<uintptr_t>(w.get()));
    s.timer = makeShared<CEventLoopTimer>(
        SHRINK,
        [moveArgs, orig](SP<CEventLoopTimer> self, void*) {
            for (auto it = g_shrinking.begin(); it != g_shrinking.end(); ++it) {
                if (it->timer != self)
                    continue;
                const auto win = it->w.lock();
                const auto pos = it->pos, size = it->size;
                g_shrinking.erase(it);
                if (!win || !win->m_isMapped)
                    return;
                orig(moveArgs);
                win->m_realSize->setValueAndWarp(size);
                win->m_realPosition->setValueAndWarp(pos);
                win->m_alpha->setValueAndWarp(1.F);
                return;
            }
        },
        nullptr);
    g_pEventLoopManager->addTimer(s.timer);
    g_shrinking.push_back(std::move(s));
    return {};
}

static double nowSeconds() {
    return std::chrono::duration<double>(std::chrono::steady_clock::now().time_since_epoch()).count();
}

static void hkPopin(void* self, PHLWINDOW w, bool close, float minPerc) {
    ((popinFn)g_popinHook->m_original)(self, w, close, minPerc);
    if (close && w) {  // the app's last window goes back toward its icon
        forgetShrinking(w, false);
        if (lastOfItsApp(w))
            if (auto icon = iconFor(w))
                shrinkInto(w, *icon, false);  // closing fades it already
        return;
    }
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

static SDispatchResult setIcons(std::string args) {
    auto icons = nexa::parseIcons(args);
    if (!icons)
        return {.success = false, .error = "nexaicons: want layer=NAMESPACE CLASS:X:Y ..."};
    g_icons = std::move(*icons);
    return {};
}

static void* findOne(const std::string& name, const std::string& qualified) {
    void* target = nullptr;
    int   found  = 0;
    for (const auto& f : HyprlandAPI::findFunctionsByName(g_handle, name))
        if (f.demangled.find(qualified) != std::string::npos) {
            target = f.address;
            found++;
        }
    return found == 1 ? target : nullptr;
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

    if (void* target = findOne("animationPopin", "CDesktopAnimationManager::animationPopin")) {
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
    HyprlandAPI::addDispatcherV2(g_handle, "nexaicons", setIcons);
    // Minimising into the icon: optional; without it windows minimise as usual.
    if (void* target = findOne("moveActiveToWorkspaceSilent", "CKeybindManager::moveActiveToWorkspaceSilent")) {
        g_moveHook = HyprlandAPI::createFunctionHook(g_handle, target, (void*)&hkMoveSilent);
        if (g_moveHook && !g_moveHook->hook())
            g_moveHook = nullptr;
    }
    return {"nexa-hypr", "NexaOS: windows open from and go back to their Orbit icons", "NexaOS", "1.1"};
}

APICALL EXPORT void PLUGIN_EXIT() {
    // Hyprland removes the plugin's hooks and dispatchers itself.
    for (auto& s : g_shrinking)
        if (s.timer)
            s.timer->cancel();
    g_shrinking.clear();
    g_pending.reset();
}
