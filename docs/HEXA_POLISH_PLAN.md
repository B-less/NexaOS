# Hexa 2: Apple-level polish in NexaOS's own look (plan, 2026-12-23)

The goal is to make NexaOS feel as smooth and finished as iOS and macOS do,
without copying them. What makes those systems feel good is the craft, not
the layout:

- frosted glass with depth
- motion that follows the finger and settles like a spring
- a strict type scale and spacing grid
- soft, even rounded corners
- quiet colours with one clear accent
- the same details everywhere

We take that craft and keep our own shapes: Orbit, Deck, Signals, Strata,
Constellation, hexagon window buttons and the Living backgrounds.

Decisions (2026-12-23, by the owner):

- **Look:** Apple-quality, own identity. AGENTS.md stays as it is ("don't
  copy macOS, Windows or GNOME layouts, icons or wording"). There is no top
  menu bar clone, no magnifying dock and no "Control Centre".
- **Language:** Rust, C and Python as now. Swift on Linux has no SwiftUI,
  AppKit or UIKit, so it would not change how anything looks. The look
  comes from the theme, the toolkit and the compositor.
- **Not usable:** Apple's fonts (SF Pro) and symbols (SF Symbols) are
  licensed for Apple platforms only, so they never ship. We keep Inter (SIL
  Open Font License), which already sits close to the same reading
  comfort.

## Where we start (measured 2026-12-23)

| Part | Today | Limits |
|---|---|---|
| Compositor, GPU machines | Hyprland 0.54, with blur, 12 px rounding, shadows and `nexa` bezier animations | Animations are bezier only; blur is not tuned per surface |
| Compositor, CPU / VMs | Sway 1.12, pixman renderer | No blur, no rounded corners, no shadows. SwayFX is not in Alpine 3.24, and its effects need GLES, so they wouldn't run on pixman anyway |
| Apps | About 120 Python GTK3 windows, plus NexaLang apps (generated C, GTK3) | GTK3 CSS has no transforms and no springs, and it draws on the CPU |
| Screen-edge parts | About 17,000 lines of C (Orbit, Deck, Signals, Strata, Living, lock screen…), GTK3 with gtk-layer-shell | Motion is hand-written per tool |
| Tokens | `common/nexa_common/design.py`: Inter 10 pt, radius 6/10/16, one ease-out curve, 160/240/320 ms | Small type scale, no materials, no elevation scale |
| Icons | Font Awesome plus our own hexagon frames | Mixed stroke weights; Font Awesome isn't ours |

Available in Alpine 3.24: `gtk4.0` 4.22, `gtk4-layer-shell` 1.3,
`libadwaita` 1.9 and `font-inter` 4.1, which has the Inter Display optical
size.

## The design: what Hexa 2 adds

1. **Materials.** Three glass levels: thin (Signals, menus), regular (Deck,
   Orbit, the bar) and thick (sheets, the lock screen panel).
   - Each level is a translucent fill, compositor blur behind it, a 1 px
     inner highlight on the top edge, and a soft shadow.
   - On Sway/pixman, the 2 GB profile, or with the new **Reduce
     transparency** setting on, each level falls back to a solid colour
     that still looks intentional.
   - For Sway, panels paint a pre-blurred copy of the wallpaper behind
     themselves. That gives the glass look at almost no cost. The copy is
     refreshed when the wallpaper or the Living background changes.
2. **Type.**
   - The scale: display 26, large title 20, title 15 semibold, headline
     12 semibold, body 11, caption 9.
   - Inter Display from 20 pt up, with slightly tighter letter spacing on
     large titles.
   - Tabular numbers in Pulse, clocks and tables.
3. **Shape.**
   - Radii of 8, 12, 18 and 26 px.
   - The concentric rule: an inner corner equals the outer corner minus the
     padding, so nested cards never look pinched.
   - An 8 px spacing grid with 4 px half-steps.
4. **Elevation.** Four shadow levels, from resting to floating, each with a
   wide soft shadow plus a tight contact shadow. In dark themes elevation
   shows as a lighter surface instead of a stronger shadow.
5. **Motion.**
   - Springs instead of fixed curves. There will be one small spring solver
     (`tools-c/common/nexa-spring.h`, also used from Rust) with three
     presets: snappy (state), smooth (panels), gentle (pages).
   - Gestures hand their speed to the spring, so a flick keeps its
     momentum.
   - Hyprland gets bezier curves that match the springs.
   - Reduce motion still turns every motion into a short fade.
6. **Colour.**
   - Calmer neutrals and one accent per theme. Semantic colours stay:
     success, warning, danger, info.
   - Text contrast stays at 4.5:1 at least, checked by the existing theme
     tests.
7. **Icons.** One line-icon set with one stroke weight and two sizes, in
   our hexagon frames for apps.
   - Option A: start from an openly licensed set (Lucide, ISC licence, or
     Phosphor, MIT), vendored as SVG, and redraw where it looks generic.
   - Option B: draw our own.
   - Font Awesome goes.
   - The cursor gets our own theme in place of Adwaita.

## Glass, everywhere it fits

Today Hyprland already blurs the layer panels (`waybar` and `nexa-*`)
behind the screen edge, with size 8 and 3 passes. Hexa 2 takes glass much
further.

| Effect | Where | How | GPU machines | CPU / VMs |
|---|---|---|---|---|
| Frosted blur | Orbit, Deck, Signals, bar, Nexus, menus, lock screen panel | Hyprland layer rules, blur tuned per glass level | Yes | Pre-blurred wallpaper copy |
| Glass in apps | Settings and Files sidebars, title bars, toolbars, sheets | Transparent GTK backgrounds where the material applies, plus Hyprland blur for those windows | Yes | Solid tint |
| Vibrancy (the tint follows what's behind) | All glass | Hyprland `vibrancy`, and text and icons drawn a little brighter on glass | Yes | Tint from wallpaper colours |
| Edge light | Every glass edge | A thin highlight on the top and left edges, brighter where the pointer is near; drawn by our own C/GTK code | Yes | Yes (cheap) |
| Grain | All glass | Hyprland blur `noise`, so large glass doesn't band | Yes | Baked into the copy |
| Glass that changes shape | Deck cards growing from the bar, Signals merging into a stack, the Nexus button opening into Nexus | Springs drive size and corner radius together, so glass stretches instead of popping | Yes | Yes, without blur |
| Lensing (edges bend what's behind, like a real lens) | Orbit's rail, Deck's cards (Hyprland) | Done: nexa-lens.so (tools-cpp/nexa-hypr/lens.cpp), a refraction shader on Hyprland's own blur, 14 px from the edge, plus a rim light. Not the lock screen: Hyprland doesn't blur the lock screen (it is a session-lock surface, drawn by nexa-locker itself), so its clock would need its own lens in nexa-locker | Done 2026-12-23 | No |

Rules for glass:
- **Text on glass stays readable.** If the content behind glass would drop
  text contrast below 4.5:1, the glass gets thicker (more tint) for that
  moment.
- **One layer of glass at a time.** Glass never sits on glass; a card on a
  glass panel is solid.
- **Reduce transparency** turns all glass solid. The 2 GB profile does the
  same, and the switch in Settings can turn it back on.

## Phases

Each phase ships on its own and is checked with screenshots (both themes),
memory and CPU before and after, and on the 2 GB profile.

### P1: tokens and a GTK3 CSS refresh (fast, visible), done 2026-12-23
- [x] Hexa 2 tokens in `design.py`: type scale (body stays 10 pt, because
  layouts are sized for it; Inter Display for large type), radii 8/12/18/26
  with the concentric rule, four elevation levels, three materials, spring
  presets with a spring solver, and `material_alpha()`. `themes.py` adds
  `@nexa_material_thin`/`_regular`/`_thick`, which are solid without glass.
- [x] `design.base_css()`: every stock control in the theme's colours.
  - Covers buttons, pill switches, thin sliders and progress, checks and
    radios, lists, inset grouped cards (`nexa-group`), sidebars, tree views,
    segmented tabs, number fields, thin-glass menus, popovers and tooltips,
    hairline separators, thin scrollbars and focus rings.
  - Loaded just below the apps' own CSS, so an app that styles a widget
    keeps its look.
  - Gives type classes from `nexa-display` to `nexa-caption`.
  - Follows Reduce motion live.
- [x] **Reduce transparency**, in Settings → Accessibility (next to Reduce
  motion, where people look for it).
  - It makes app glass, Waybar, the terminal, Orbit, Deck and Signals solid
    (via `lock.conf`'s opacity), and turns Hyprland's blur off.
  - The person's own glass and opacity choices are kept for when it's off.
  - Appearance says when it is on.
- [x] Fixed on the way: Settings showed a black frame round its sidebar
  whenever the window was solid. This was an old bug, since glass off with
  living backgrounds off did it too.
- [x] `python3 -m nexa_common.gallery`: every control in one window, for
  before/after screenshots.
- **Checked:**
  - `common/tests/test_hexa2.py` (tokens, springs, materials, contrast
    4.5:1 for button, selected and caption text in all six themes, Reduce
    transparency end to end, GTK parses the sheet in every theme).
  - The whole Python suite in the Alpine container.
  - Screenshots of the gallery (Horizon, Daybreak), Settings, Files, Pulse
    and Notes, before and after.
- **Cost:** Settings 91.8 → 92.5 MB RSS (+0.6 MB, 3 runs each), start-up
  to first frame 0.57 → 0.47 s (no slower; within noise).
- **Not yet:** apps that style their own controls (Settings' nav buttons,
  Files' toolbar) keep their older look until each moves to the classes in
  P3/P4.

### P2: compositor and glass, done 2026-12-23
- **Hyprland** (`scripts/generate-configs.sh`, `themes.hypr_glass_conf`):
  continuous corners (14 px, `rounding_power 2.6`); blur size 10, 3
  passes, vibrancy 0.2, noise 0.02, on menus and pop-ups too; a wider,
  softer shadow (range 30, offset 6 px down), lighter on windows in the
  background; inactive windows at 0.97. Blur per surface: the bar, Orbit,
  Deck, Signals, Nexus, the assistant and their pop-up menus; Nexus opens
  forward from the middle. A quick three-finger flick is enough to change
  layer (`workspace_swipe_min_speed_to_force`).
- **Motion:** Hyprland only takes Bézier curves, so `design.spring_bezier()`
  fits one to each spring (within 4 %); its speeds are the springs' settle
  times (snappy 321 ms, smooth 383 ms, gentle 675 ms). Opening uses
  snappy, closing is quicker, layers slide with gentle.
  `common/tests/test_hexa2_motion.py` keeps the curves in step.
- **Springs in C** (`tools-c/nexa-frost/glass.h`): the same presets and
  maths as design.py, solved exactly each frame (any frame time gives the
  same path, and a change of target mid-way keeps the speed). Orbit's fold
  slides with it in place of a fixed step.
- **Sway:** `nexa-frost` (C) writes a blurred, slightly more colourful copy
  of the wallpaper per screen size to `~/.cache/nexa` (a quarter size,
  14–22 KB; a few ms, and nothing is redone until the wallpaper changes).
  It runs at login and when Settings changes the wallpaper. Orbit, Deck and
  Signals paint it where they sit on the screen, under their tint at the
  material's alpha (`glass.h`), with a thin edge light; the bar does the
  same through a stylesheet nexa-frost writes (`waybar-frost.css`), and
  nexa-bar uses it on Sway. Before nexa-frost has run they stay as solid as
  before. Reduce transparency makes all of it solid.
- **Checked:** `scripts/test-hypr-config.sh` (Hyprland's own
  `--verify-config` on the generated config, glass on/off × Reduce
  transparency × Reduce motion: 8/8); `make -C tools-c/nexa-frost test`
  (springs against the exact curve and design.py, glass alpha, the blur);
  the Deck (30), Signals (25) and Orbit (60) headless tests, now with the
  frost made first, as at login; the bar in a headless Sway with waybar.
- **Cost:** drawing the frost behind a 420×100 card takes about 0.1 ms
  more on the processor (Deck redraws its cards each frame while it
  slides: about 1 ms a frame). Each panel holds the frost image, 0.25 MB
  at 1280×800 and 0.5 MB at 1920×1080, on Sway only. Nothing changes on
  Hyprland but its settings.
- **Windows open from where they were launched** (added after P2, once C++
  was allowed): `tools-cpp/nexa-hypr`, a Hyprland plugin. Orbit says where
  the icon was clicked (`nexalaunchfrom`), and the app's next window pops
  in from there with Hyprland's own curve. It hooks one function
  (`animationPopin`) and changes nothing if it isn't there; it refuses a
  Hyprland it wasn't built for; `nexa-hypr-plugin` loads it after start-up
  and keeps it off for a Hyprland version it crashed. Checked: built
  against Alpine's Hyprland 0.54.3, every symbol it needs is exported by
  that Hyprland, the launch logic's unit tests, the loader in 7 cases,
  Orbit's command through a stand-in socket. Not yet run inside Hyprland:
  that needs a GPU (this build machine has none).
- **The plugins are off by default** (since the black screen on a GTX 970):
  Hyprland's plugin API looks functions up with `nm`, which NexaOS doesn't
  ship, so they had never been active on a real system. Found with dlsym
  instead, both load in a VM, and Hyprland crashes when the lock screen is
  unlocked. To do before they come back: find that crash. For testing:
  `on` or `nolens` in `~/.config/nexa/hypr-plugin`.
- **Never a black screen** (`power/nexa-session-guard`): after a crash the
  desktop starts again with simpler graphics, then with Sway;
  `~/.cache/nexa/desktop-crashes` keeps the logs. Settings > Display >
  Graphics says which level is used, saves a report to Documents and can try
  the full effects again. NexaOS doesn't use
  Hyprland's own safe mode, which loads no config. NVIDIA (nouveau) gets
  the lighter glass from before Hexa 2.
- **Minimise into Orbit, close toward the icon** (same plugin): Orbit keeps
  it told where each app's icon is (`nexaicons`). Minimising (any app's
  title bar, Orbit, Constellation: all `movetoworkspacesilent
  special:minimized`) shrinks the window into its icon before it goes;
  bringing it back grows it out of the icon; an app's last window closes
  toward its icon. Apps without an icon, Orbit folded away, and Reduce
  motion keep Hyprland's own animations. Same checks and the same caveat.
- **Live previews in Constellation** (Super+Tab), on Sway and Hyprland:
  each star shows its window's picture inside the hexagon (the icon
  becomes a badge), and the picked window a larger preview beside its
  star. Pictures come from `grim -T` (the compositor's
  ext-image-copy-capture; windows on other layers and minimised ones
  too), one at a time, kept in memory only: the picked one every 1.5 s,
  the others every 6 s, only while the sky is open. Checked in the
  headless Sway (CPU only): every star gets its window's own colour,
  the preview shows the picked window; +0.2 MB of Orbit's own memory.
- **Not done:** rounded
  corners on Sway (Sway 1.12 can't round windows; SwayFX, which can, isn't
  in Alpine 3.24, so it wasn't measured); the frost on a second screen of a
  different size is right for the panels but the bar uses the first
  screen's; apps' windows on Sway stay see-through without the frost (P3
  draws their backgrounds).

### P3: GTK4, surface by surface
GTK4 draws on the GPU, which gives smooth 60 fps transitions, kinetic
scrolling and better popovers. It also has `gtk4-layer-shell` for the
screen-edge tools.

- **Order:**
  1. shared code (`titlebar.py`, themes)
  2. Settings
  3. Files
  4. Pulse
  5. Nexus
  6. the other apps
  7. the C tools
  8. NexaLang's generated code (the `ui` and `web` modules move to GTK4
     and webkitgtk-6.0)
- **No libadwaita look:** it is GNOME's style. Use plain GTK4 with our CSS.
  We may borrow only libadwaita's spring animation class, if that is
  simpler than our own.
- **Risk** (measured below): on CPU-only machines GTK4 falls back to software drawing.
  Measure the frame time and memory of Settings under pixman, with
  `GSK_RENDERER=cairo`, before moving more apps. If it is worse than GTK3,
  CPU machines keep the GTK3 versions until it isn't.
- Each app keeps working on GTK3 until its GTK4 version passes its tests
  and screenshots.

**Measured 2026-12-23** (`sh scripts/bench-gtk4.sh`: the same Settings-like
window, a headless Sway drawing on the CPU, 2 cores, medians of 3 runs):

| | Start | Own memory | Page slide: CPU per frame | Scrolling: CPU per frame |
|---|---|---|---|---|
| GTK 3.24.52 | 324 ms | 55 MB | 6.3 ms | 5.6 ms |
| GTK 4.22.4, its default (GL, in software here) | 340 ms | 159 MB | 11.0 ms | 10.5 ms |
| GTK 4.22.4, `GSK_RENDERER=cairo` | 291 ms | 68 MB | 3.5 ms | 7.1 ms |

All three keep 60 fps. GTK 4's GL renderer is too heavy without a GPU; its
cairo renderer is as light as GTK 3 (faster to start and to slide, a little
more for scrolling, 13 MB more). So: GTK 4 everywhere, and Sway on the CPU
sets `GSK_RENDERER=cairo` for the session (nexa-desktop). No GTK 3 copies
are kept for CPU machines.

**How apps move:** `common/nexa_common/gtk4compat.py`. An app imports it
instead of `gi.require_version("Gtk", "3.0")` and its GTK 3 code runs on
GTK 4: `pack_start`, `add`, `show_all`, `Dialog.run()`, the old key, focus,
hover and `draw` signals, icon sizes, the screen-wide CSS calls and so on
are answered with their GTK 4 equivalents. The shared modules
(`titlebar.py`, `themes.py`, `visuals.py`...) follow whichever GTK the app
loaded. `themes.py` writes `gtk-4.0/settings.ini` and `gtk-4.0/gtk.css` as
well as the GTK 3 ones, and the image ships `gtk4.0` (12 MB).

The shim also keeps apps readable by Nexa AI and screen readers, where
GTK 4 shows less than GTK 3 did: a slider is named by its value text, a
search field "Search" (its hint as the description), and a dropdown by its
current choice, with its choices at the end of its description
("Choices: A; B"); `nexa-screen` picks one through AT-SPI's
`Selection.SelectChild`.

- **Settings: on GTK 4 (2026-12-23).** All 23 pages open in light and dark;
  its suites pass as on GTK 3 (`test-settings-devices` 27, `test-magic-page`
  17, `test-living` 14, `test-nexa-link-ui` 13) and so does Nexa AI using it
  (`test-nexa-screen`, 27).
- **Next:** Files, then Pulse.

### P4: the surfaces themselves
- **Lock screen (done 2026-12-23):** a large clock in Inter Display on a
  thick glass hexagon (the wallpaper bends at its edges, the lens plugin's
  maths drawn by `nexa-locker` itself, since Hyprland can't blur a lock
  screen), springs in on lock and out on unlock, and a "While you were
  away" column of tabs, one per app (`nexa-signald`'s `glance`). Settings >
  Notifications > On the lock screen: app names and counts (default),
  everything, or nothing; the service applies it, so the lock screen never
  receives words it mustn't show. Reduce transparency makes the glass
  solid; Reduce motion stops the springs. `sh scripts/test-locker.sh`.
- **Orbit:** glass rail; icons scale with a spring on hover; activity rings
  stay.
- **Deck:** cards slide out with a spring and expand in place; sliders you
  can drag across the card's whole width.
- **Signals:** thin glass capsules that drop into the bar's edge, with
  swipe to dismiss.
- **Nexus:** a search field first, a grid of hexagon app icons, and a
  spring open from the Nexus button.
- **Settings:**
  - a sidebar with large page titles
  - inset grouped rows
  - search across every setting
  - changes animate in place, with no page reloads
- **Windows and dialogs:** hexagon buttons stay. Dialogs become sheets that
  slide down from the title bar. Context menus get thin glass and spring
  in.
- **Touch (tablet profile, see `docs/MOBILE_PLAN.md`):** 44 px touch
  targets, edge swipes, kinetic scrolling everywhere, and the on-screen
  keyboard in the same glass.

### P5: the last few details
- Empty states, loading skeletons in place of spinners, and progress that
  never jumps backwards.
- Every transition checked for layout jumps.
- The Nexa sound set from `TODOnexa_identity.md`, phase 4, tuned to the
  springs.
- App icons redrawn in the new icon set.

## How it is checked

- **Screenshots:** every surface in light and dark, before and after,
  through `scripts/test-app-headless.sh`. Kept in `docs/screens/hexa2/`.
- **Smoothness:** GTK4 apps log frame times from the frame clock during a
  scripted page change. The aim is 60 fps on the GTX 970 and no dropped
  frames above 33 ms under pixman.
- **Cost:** memory and CPU of each changed part, before and after, written
  into this file. No phase may push the 2 GB profile past its budget.
- **Accessibility:** contrast tests in `common/tests`, reduce motion and
  reduce transparency on and off, and keyboard-only use of every surface.

## Rough size

- **P1:** about a week, and it brings most of the visible change.
- **P2:** one to two weeks.
- **P3:** the big one, about 1–2 days per app over about 120 windows, plus
  the C tools. Done gradually.
- **P4 and P5:** run alongside P3, as each surface moves.
