"""Hexa, the NexaOS design language: the shared tokens every part of the
desktop draws from (type, shape, spacing, depth, materials, motion), plus the
hexagon geometry used for window buttons and other hex shapes. Colours live
in themes.py. See docs/ROADMAP.md, "Our own identity", and
docs/HEXA_POLISH_PLAN.md (Hexa 2). No GTK here.
"""
import math

# Type: Inter for the interface, JetBrains Mono for code and the terminal
# (both SIL Open Font License, packaged as font-inter / font-jetbrains-mono).
# Inter Display is Inter's optical size for large type (font-inter 4).
FONT_UI = "Inter"
FONT_DISPLAY = "Inter Display"
FONT_MONO = "JetBrains Mono"
FONT_UI_SIZE = 10          # points; GTK's base size (layouts are sized for it)
FONT_MONO_SIZE = 11
# Points. "body" is GTK's base size; the rest are the Hexa 2 steps.
TYPE_SCALE = {"caption": 8.5, "footnote": 9, "body": 10, "label": 10, "headline": 10.5,
              "title": 12, "heading": 15, "large_title": 17, "display": 22}

# Shape and spacing (pixels). Nested shapes follow the concentric rule: an
# inner corner is the outer corner minus the padding between them.
RADIUS = {"small": 8, "medium": 12, "large": 18, "xlarge": 26}
SPACING = (4, 8, 12, 16, 24, 32)


def inner_radius(outer, padding):
    """The corner for a shape nested `padding` px inside one with `outer`."""
    return max(0, outer - padding)


# Depth: four shadow levels, each a wide soft shadow plus a tight contact
# shadow (GTK CSS box-shadow values). Dark themes add lift with a lighter
# surface too, so the shadow can stay soft there.
ELEVATION = {
    0: "none",
    1: "0 1px 2px alpha(black, 0.16), 0 1px 1px alpha(black, 0.10)",
    2: "0 4px 12px alpha(black, 0.18), 0 1px 3px alpha(black, 0.12)",
    3: "0 10px 28px alpha(black, 0.24), 0 2px 6px alpha(black, 0.14)",
    4: "0 18px 48px alpha(black, 0.30), 0 4px 12px alpha(black, 0.16)",
}

# Materials: how solid each glass level is (0..1) where the compositor blurs
# what is behind it (Hyprland), and where it can't (Sway): unblurred glass
# has to be nearly solid to stay readable. Reduce transparency makes all of
# them 1.0 (solid).
MATERIALS = {
    "thin":    {"blurred": 0.58, "unblurred": 0.88},   # Signals, menus, tooltips
    "regular": {"blurred": 0.72, "unblurred": 0.93},   # Deck, Orbit, the bar
    "thick":   {"blurred": 0.86, "unblurred": 0.97},   # sheets, the lock panel
}


def material_alpha(level, blurred, reduce_transparency=False):
    if reduce_transparency:
        return 1.0
    return MATERIALS[level]["blurred" if blurred else "unblurred"]


# Motion. CSS transitions (GTK3 can't do springs) use one curve and three
# durations; drawn motion (C tools, gestures) uses springs. "Reduce motion"
# sets every duration to 0 (Settings > Accessibility).
DURATION_MS = {"state": 160, "panel": 240, "page": 320}
EASE_OUT = "cubic-bezier(0.22, 1, 0.36, 1)"

# Springs: response (seconds, roughly the time to settle) and damping ratio
# (1.0 = no overshoot, lower = a little bounce).
SPRINGS = {
    "snappy": {"response": 0.25, "damping": 0.86},   # state changes, toggles
    "smooth": {"response": 0.38, "damping": 0.92},   # panels sliding out
    "gentle": {"response": 0.50, "damping": 1.00},   # pages, large moves
}


def spring(t, response, damping, velocity=0.0):
    """Position (0 -> 1) of a spring released at t=0 from 0 towards 1, with
    starting velocity in units/second (a flick hands its speed over)."""
    if t <= 0:
        return 0.0
    w = 2 * math.pi / response          # undamped angular frequency
    if damping < 1:
        wd = w * math.sqrt(1 - damping * damping)
        a = damping * w
        b = (a - velocity) / wd
        return 1 - math.exp(-a * t) * (math.cos(wd * t) + b * math.sin(wd * t))
    # critically damped
    return 1 - math.exp(-w * t) * (1 + (w - velocity) * t)


def settle_ms(response, damping, tolerance=0.002):
    """How long until the spring stays within `tolerance` of its target."""
    step = 1 / 240
    t, last_out = 0.0, 0.0
    while t < 5:
        if abs(1 - spring(t, response, damping)) > tolerance:
            last_out = t
        t += step
    return int(round((last_out + step) * 1000))


def _bezier_y_at(x, x1, y1, x2, y2):
    """y of a CSS-style cubic-bezier(x1, y1, x2, y2) at progress x."""
    t = x
    for _ in range(12):  # Newton on x(t) = x
        xt = 3 * (1 - t) ** 2 * t * x1 + 3 * (1 - t) * t * t * x2 + t ** 3
        dx = 3 * (1 - t) ** 2 * x1 + 6 * (1 - t) * t * (x2 - x1) + 3 * t * t * (1 - x2)
        if abs(dx) < 1e-6:
            break
        t = min(1.0, max(0.0, t - (xt - x) / dx))
    return 3 * (1 - t) ** 2 * t * y1 + 3 * (1 - t) * t * t * y2 + t ** 3


def spring_bezier(name):
    """The cubic-bezier (x1, y1, x2, y2) and duration (ms) closest to the
    spring preset `name`, for places that only take curves (Hyprland, GTK
    CSS). Fitted by least squares over the settle time."""
    sp = SPRINGS[name]
    ms = settle_ms(**sp)
    samples = [(i / 60, spring(i / 60 * ms / 1000, **sp)) for i in range(61)]

    def err(c):
        return sum((_bezier_y_at(x, *c) - y) ** 2 for x, y in samples)
    best, step = [0.2, 0.8, 0.3, 1.0], 0.2
    e = err(best)
    while step > 0.002:
        improved = False
        for i in range(4):
            for d in (step, -step):
                c = list(best)
                c[i] += d
                if i in (0, 2):
                    c[i] = min(1.0, max(0.0, c[i]))
                ce = err(c)
                if ce < e:
                    best, e, improved = c, ce, True
        if not improved:
            step /= 2
    return tuple(round(v, 3) for v in best), ms


# Window buttons: hexagons, pointy-top.
HEX_BUTTON_RADIUS = 7.0
HEX_BUTTON_SIZE = (30, 28)


def hex_points(cx, cy, r, pointy_top=True):
    """Corner points of a regular hexagon centred on (cx, cy)."""
    start = -90 if pointy_top else 0
    return [(cx + r * math.cos(math.radians(start + 60 * i)),
             cy + r * math.sin(math.radians(start + 60 * i))) for i in range(6)]


def global_css(reduce_motion=False):
    """GTK CSS every Nexa app loads (through titlebar.py) one level above the
    apps' own stylesheets: the typeface, the shared motion for state
    changes, and text fields. Keep it small: it beats every app's rules."""
    ms = 0 if reduce_motion else DURATION_MS["state"]
    return f"""
* {{ font-family: "{FONT_UI}", sans-serif; }}
textview.monospace, .monospace {{ font-family: "{FONT_MONO}", monospace; }}
button, row, notebook tab, entry, switch, scale slider, check, radio, menuitem {{
    transition: background-color {ms}ms {EASE_OUT}, color {ms}ms {EASE_OUT},
                box-shadow {ms}ms {EASE_OUT}, border-color {ms}ms {EASE_OUT};
}}
button:active {{ box-shadow: inset 0 1px 3px alpha(black, 0.25); }}
/* Text fields follow the theme everywhere (GTK's default is a flat grey),
   with a soft focus ring. */
entry {{ background-image: none; background-color: @nexa_field; color: @nexa_text_strong;
         border: 1px solid @nexa_border; border-radius: {RADIUS["small"]}px; }}
entry:focus {{ border-color: @nexa_accent; box-shadow: 0 0 0 3px alpha(@nexa_accent, 0.28); }}
entry image {{ color: @nexa_muted; }}
spinbutton entry, spinbutton entry:focus, combobox entry {{ border: none; border-radius: 0; box-shadow: none;
         background-color: transparent; }}
"""


def base_css(reduce_motion=False):
    """Hexa 2: every stock GTK control in the theme's colours (@nexa_*,
    themes.app_palette), loaded *below* the apps' own stylesheets so an app
    that styles a widget keeps its look. Type classes for apps to use:
    .nexa-display, .nexa-large-title, .nexa-title, .nexa-headline,
    .nexa-subtitle, .nexa-caption, .nexa-numeric; containers: .nexa-group
    (an inset grouped list), .nexa-card, .nexa-sidebar."""
    r, ts = RADIUS, TYPE_SCALE
    ms = 0 if reduce_motion else DURATION_MS["state"]
    pill = 999
    return f"""
/* Type */
.nexa-display {{ font-family: "{FONT_DISPLAY}", "{FONT_UI}", sans-serif; font-size: {ts["display"]}pt;
                 font-weight: 700; letter-spacing: -0.4px; color: @nexa_text_strong; }}
.nexa-large-title {{ font-family: "{FONT_DISPLAY}", "{FONT_UI}", sans-serif; font-size: {ts["large_title"]}pt;
                     font-weight: 700; letter-spacing: -0.2px; color: @nexa_text_strong; }}
.nexa-title {{ font-size: {ts["title"]}pt; font-weight: 600; color: @nexa_text_strong; }}
.nexa-headline {{ font-size: {ts["headline"]}pt; font-weight: 600; color: @nexa_text_strong; }}
.nexa-subtitle {{ color: @nexa_muted; }}
.nexa-caption {{ font-size: {ts["caption"]}pt; color: @nexa_muted; }}
.nexa-numeric {{ font-feature-settings: "tnum"; }}

window.background {{ color: @nexa_text; }}
label:disabled {{ color: @nexa_disabled; }}
separator {{ background-color: alpha(@nexa_border, 0.7); min-width: 1px; min-height: 1px; }}
*:focus {{ outline-color: alpha(@nexa_accent, 0.7); outline-style: solid; outline-width: 2px;
           outline-offset: 1px; -gtk-outline-radius: {r["small"]}px; }}

/* Buttons */
button {{ background-image: none; background-color: @nexa_surface_hi; color: @nexa_text_strong;
          border: 1px solid alpha(@nexa_border, 0.8); border-radius: {r["small"]}px;
          padding: 5px 14px; min-height: 22px; text-shadow: none; -gtk-icon-shadow: none;
          box-shadow: {ELEVATION[1]}, inset 0 1px @nexa_edge; }}
button:hover {{ background-color: @nexa_hover; }}
button:active, button:checked {{ background-color: @nexa_selected; color: @nexa_selected_text;
                                 box-shadow: inset 0 1px 2px alpha(black, 0.22); }}
button:disabled {{ background-color: alpha(@nexa_surface_hi, 0.45); color: @nexa_disabled;
                   border-color: alpha(@nexa_border, 0.4); box-shadow: none; }}
button.suggested-action {{ background-color: @nexa_accent; color: @nexa_on_accent; border-color: transparent; }}
button.suggested-action:hover {{ background-color: @nexa_accent_hover; }}
button.destructive-action {{ background-color: @nexa_crit; color: @nexa_on_accent; border-color: transparent; }}
button.destructive-action:hover {{ background-color: @nexa_crit_hover; }}
button.flat, button.image-button.flat, combobox button.flat {{ background-color: transparent;
          border-color: transparent; box-shadow: none; }}
button.flat:hover {{ background-color: alpha(@nexa_text, 0.08); }}
button.flat:disabled {{ background-color: transparent; }}
button.circular {{ border-radius: {pill}px; padding: 5px; }}

/* Switches: a pill with a white knob */
switch {{ background-image: none; background-color: alpha(@nexa_text, 0.20); border: none;
          border-radius: {pill}px; min-width: 22px; min-height: 22px; padding: 0;
          box-shadow: inset 0 1px 2px alpha(black, 0.18); color: transparent; font-size: 0; }}
switch:checked {{ background-color: @nexa_accent; }}
switch:disabled {{ opacity: 0.5; }}
switch image {{ color: transparent; -gtk-icon-shadow: none; }}
switch slider {{ background-image: none; background-color: #ffffff; border: none; margin: 2px;
                 border-radius: {pill}px; min-width: 20px; min-height: 20px;
                 box-shadow: 0 1px 3px alpha(black, 0.35); transition: all {ms}ms {EASE_OUT}; }}

/* Sliders and progress */
scale trough {{ background-image: none; background-color: alpha(@nexa_text, 0.16); border: none;
                border-radius: {pill}px; min-height: 4px; min-width: 4px; }}
scale highlight {{ background-image: none; background-color: @nexa_accent; border: none;
                   border-radius: {pill}px; }}
scale slider {{ background-image: none; background-color: #ffffff; border: none; border-radius: {pill}px;
                min-width: 18px; min-height: 18px; margin: -7px;
                box-shadow: 0 1px 3px alpha(black, 0.35), 0 0 0 1px alpha(black, 0.06); }}
scale slider:hover {{ background-color: #f4f4f6; }}
scale:disabled highlight {{ background-color: @nexa_disabled; }}
progressbar trough {{ background-image: none; background-color: alpha(@nexa_text, 0.14); border: none;
                      border-radius: {pill}px; min-height: 6px; }}
progressbar progress {{ background-image: none; background-color: @nexa_accent; border: none;
                        border-radius: {pill}px; min-height: 6px; }}
levelbar block.filled {{ background-color: @nexa_accent; border: none; }}
levelbar block.empty {{ background-color: alpha(@nexa_text, 0.14); border: none; }}

/* Check boxes and radio buttons */
check, radio {{ background-image: none; background-color: @nexa_field; color: transparent;
                border: 1px solid alpha(@nexa_text, 0.35); min-width: 16px; min-height: 16px;
                -gtk-icon-shadow: none; box-shadow: none; }}
check {{ border-radius: 5px; }}
radio {{ border-radius: {pill}px; }}
check:hover, radio:hover {{ border-color: @nexa_accent; }}
check:checked, radio:checked, check:indeterminate {{ background-color: @nexa_accent;
                border-color: @nexa_accent; color: @nexa_on_accent; }}
check:disabled, radio:disabled {{ opacity: 0.5; }}

/* Lists: plain lists stay on the window's glass; .nexa-group is a card of rows */
list {{ background-color: transparent; color: @nexa_text; border-color: alpha(@nexa_border, 0.6); }}
row {{ color: @nexa_text; }}
row.activatable:hover {{ background-color: alpha(@nexa_text, 0.06); }}
row:selected {{ background-color: @nexa_selected; color: @nexa_selected_text; }}
list.nexa-group {{ background-color: @nexa_surface; border: 1px solid alpha(@nexa_border, 0.55);
                   border-radius: {r["medium"]}px; box-shadow: inset 0 1px @nexa_edge; }}
list.nexa-group > row {{ border-bottom: 1px solid alpha(@nexa_border, 0.45); }}
list.nexa-group > row:last-child {{ border-bottom: none; }}
list.nexa-group > row:first-child {{ border-top-left-radius: {r["medium"]}px; border-top-right-radius: {r["medium"]}px; }}
list.nexa-group > row:last-child {{ border-bottom-left-radius: {r["medium"]}px; border-bottom-right-radius: {r["medium"]}px; }}
.nexa-card {{ background-color: @nexa_surface; border: 1px solid alpha(@nexa_border, 0.55);
              border-radius: {r["medium"]}px; box-shadow: {ELEVATION[1]}, inset 0 1px @nexa_edge; }}

/* A sidebar sits on the window's glass with a faint tint (never glass on glass) */
.nexa-sidebar {{ background-color: alpha(@nexa_text, 0.035); border-right: 1px solid alpha(@nexa_border, 0.5); }}
list.nexa-sidebar {{ padding: 6px 0; }}
.nexa-sidebar > row {{ border-radius: {r["small"]}px; margin: 1px 8px; padding: 2px 4px; color: @nexa_text; }}
.nexa-sidebar > row:selected {{ background-color: alpha(@nexa_accent, 0.22); color: @nexa_text_strong; }}

/* Tree views (file lists, tables) */
treeview.view {{ background-color: transparent; color: @nexa_text; }}
treeview.view:selected {{ background-color: @nexa_selected; color: @nexa_selected_text; }}
treeview.view header button {{ background-color: transparent; border: none; box-shadow: none;
                               border-bottom: 1px solid alpha(@nexa_border, 0.6); border-radius: 0;
                               color: @nexa_muted; font-weight: 600; padding: 4px 8px; }}

/* Tabs: a segmented control */
notebook {{ background-color: transparent; border: none; }}
notebook > header {{ background-color: transparent; border: none; box-shadow: none; }}
notebook > header.top > tabs {{ background-color: alpha(@nexa_text, 0.07); border-radius: {r["small"] + 2}px;
                                 padding: 2px; margin-bottom: 6px; }}
notebook > header tab {{ border: none; box-shadow: none; border-radius: {r["small"]}px; padding: 4px 14px;
                         margin: 0; min-height: 20px; color: @nexa_muted; background-color: transparent; }}
notebook > header tab:hover {{ color: @nexa_text_strong; }}
notebook > header tab:checked {{ background-color: @nexa_surface_hi; color: @nexa_text_strong;
                                  box-shadow: {ELEVATION[1]}, inset 0 1px @nexa_edge; }}
notebook > stack:not(:only-child) {{ background-color: @nexa_surface; border: 1px solid alpha(@nexa_border, 0.55);
                                     border-radius: {r["medium"]}px; }}

/* Combo boxes and number fields */
spinbutton {{ background-image: none; background-color: @nexa_field; color: @nexa_text_strong;
              border: 1px solid @nexa_border; border-radius: {r["small"]}px; box-shadow: none; }}
spinbutton button {{ background-color: transparent; border: none; border-left: 1px solid alpha(@nexa_border, 0.6);
                     border-radius: 0; box-shadow: none; padding: 0 8px; color: @nexa_text; }}
spinbutton button:hover {{ background-color: alpha(@nexa_text, 0.08); }}

/* Menus, popovers and tooltips: thin glass, raised */
menu, .menu, .context-menu {{ background-color: @nexa_material_thin; border: 1px solid alpha(@nexa_border, 0.7);
                              border-radius: {r["small"] + 2}px; padding: 4px; }}
menuitem {{ border-radius: {r["small"] - 2}px; padding: 5px 10px; color: @nexa_text; }}
menuitem:hover {{ background-color: @nexa_accent; color: @nexa_on_accent; }}
menuitem:disabled {{ color: @nexa_disabled; }}
popover.background {{ background-color: @nexa_material_thin; border: 1px solid alpha(@nexa_border, 0.7);
                      border-radius: {r["medium"]}px; }}
tooltip.background {{ background-color: @nexa_material_thin; border: 1px solid alpha(@nexa_border, 0.6);
                      border-radius: {r["small"]}px; }}
tooltip label {{ color: @nexa_text_strong; }}

/* Frames and scrollbars */
frame > border {{ border: 1px solid alpha(@nexa_border, 0.6); border-radius: {r["medium"]}px; }}
scrolledwindow undershoot, scrolledwindow overshoot {{ background-image: none; }}
scrollbar {{ background-color: transparent; border: none; }}
scrollbar slider {{ background-color: alpha(@nexa_text, 0.35); border: none; border-radius: {pill}px;
                    min-width: 7px; min-height: 7px; }}
scrollbar slider:hover {{ background-color: alpha(@nexa_text, 0.5); }}
scrollbar.overlay-indicator:not(.dragging):not(.hovering) slider {{ min-width: 3px; min-height: 3px;
                    background-color: alpha(@nexa_text, 0.3); }}
"""
