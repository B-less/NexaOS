"""Hexa 2 (docs/HEXA_POLISH_PLAN.md, phase 1): tokens, springs, materials,
Reduce transparency, and readable text on every control.
Run: python3 common/tests/test_hexa2.py"""
import json
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from nexa_common import accessconf, design, themes

failures = []


def check(label, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + label + (f"  [{detail}]" if detail and not cond else ""))
    if not cond:
        failures.append(label)


def lum(h):
    h = h.lstrip("#")
    c = [int(h[i:i + 2], 16) / 255 for i in (0, 2, 4)]
    c = [x / 12.92 if x <= 0.03928 else ((x + 0.055) / 1.055) ** 2.4 for x in c]
    return 0.2126 * c[0] + 0.7152 * c[1] + 0.0722 * c[2]


def contrast(a, b):
    hi, lo = sorted((lum(a), lum(b)), reverse=True)
    return (hi + 0.05) / (lo + 0.05)


# --- tokens
check("type scale grows from caption to display",
      design.TYPE_SCALE["caption"] < design.TYPE_SCALE["body"] < design.TYPE_SCALE["title"]
      < design.TYPE_SCALE["large_title"] < design.TYPE_SCALE["display"])
check("body stays GTK's base size (layouts are sized for it)", design.TYPE_SCALE["body"] == design.FONT_UI_SIZE)
check("radii grow small < medium < large < xlarge",
      design.RADIUS["small"] < design.RADIUS["medium"] < design.RADIUS["large"] < design.RADIUS["xlarge"])
check("concentric corners: 12 px card, 4 px padding -> 8 px inside", design.inner_radius(12, 4) == 8)
check("concentric corners never go negative", design.inner_radius(6, 10) == 0)
check("four elevation levels plus flat", sorted(design.ELEVATION) == [0, 1, 2, 3, 4])

# --- springs
for name, sp in design.SPRINGS.items():
    end = design.spring(3.0, **sp)
    peak = max(design.spring(i / 1000, **sp) for i in range(3000))
    check(f"spring '{name}' settles on its target", abs(end - 1) < 1e-4, end)
    check(f"spring '{name}' overshoots at most 2 %", peak <= 1.02, peak)
    check(f"spring '{name}' settles within 1 s", 0 < design.settle_ms(**sp) < 1000, design.settle_ms(**sp))
check("snappy settles before gentle",
      design.settle_ms(**design.SPRINGS["snappy"]) < design.settle_ms(**design.SPRINGS["gentle"]))
check("a flick carries on: velocity moves the spring further early",
      design.spring(0.05, 0.38, 0.92, velocity=8) > design.spring(0.05, 0.38, 0.92))
check("spring starts at 0", design.spring(0, 0.3, 0.9) == 0)

# --- materials
for level in design.MATERIALS:
    check(f"{level} glass is clearer where it is blurred",
          design.material_alpha(level, True) < design.material_alpha(level, False))
    check(f"Reduce transparency makes {level} glass solid", design.material_alpha(level, True, True) == 1.0)
check("thin glass is clearer than thick",
      design.material_alpha("thin", True) < design.material_alpha("regular", True) < design.material_alpha("thick", True))
t = themes.THEMES["horizon"]
solid, glassy = themes.app_palette(t), themes.app_palette(t, 0.84, "tinted", blurred=True)
check("no glass: materials are solid colours", all(solid[f"material_{lv}"].startswith("#") for lv in design.MATERIALS),
      {k: v for k, v in solid.items() if k.startswith("material")})
check("glass on Hyprland: menus are see-through", glassy["material_thin"].startswith("rgba(")
      and glassy["material_thin"].endswith(f"{design.MATERIALS['thin']['blurred']:.2f})"), glassy["material_thin"])
check("every material is in the CSS colour names",
      all(f"@define-color nexa_material_{lv} " in themes.app_palette_css(t) for lv in design.MATERIALS))

# --- the stylesheet uses only colour names the palette defines
import re
names = set(re.findall(r"@nexa_([a-z_]+)", design.base_css() + design.global_css()))
missing = names - set(solid)
check("base and global CSS use only defined colours", not missing, missing)
check("Reduce motion: no transition time in the base CSS",
      "0ms" in design.base_css(True) and f"{design.DURATION_MS['state']}ms" not in design.base_css(True))

# --- readable text on every control, every theme (4.5:1)
for key, th in themes.THEMES.items():
    p = themes.app_palette(th)
    for fg, bg, what in (("on_accent", "accent", "suggested button"), ("on_accent", "crit", "destructive button"),
                         ("text_strong", "surface_hi", "button"), ("selected_text", "selected", "selected row"),
                         ("muted", "bg", "captions")):
        cr = contrast(p[fg], p[bg])
        check(f"{key}: {what} text is readable", cr >= 4.5, f"{cr:.2f}:1")

# --- Reduce transparency through the theme
home = tempfile.mkdtemp()
cfg = os.path.join(home, ".config")
themes.apply("horizon", opacity=0.7, glass=True, home=home, reload=False)
check("glass on: Waybar is see-through", "0.70" in open(os.path.join(cfg, "waybar", "style.css")).read()
      or "rgba" in open(os.path.join(cfg, "waybar", "style.css")).read())
check("glass on: Orbit and Deck get the opacity", "opacity=0.70" in open(os.path.join(cfg, "nexa", "lock.conf")).read())
os.makedirs(os.path.join(cfg, "nexa"), exist_ok=True)
with open(accessconf.prefs_path(home), "w") as f:
    json.dump({"reduce_transparency": True}, f)
check("Reduce transparency is read back", accessconf.load(home)["reduce_transparency"] is True)
applied = themes.apply(home=home, reload=False)
lock = open(os.path.join(cfg, "nexa", "lock.conf")).read()
hypr = open(os.path.join(cfg, "hypr", "nexa-glass.conf")).read()
gtk = open(os.path.join(cfg, "gtk-3.0", "gtk.css")).read()
check("Reduce transparency: Orbit, Deck and Signals are solid", "opacity=1.00" in lock, lock)
check("Reduce transparency: no glass blur settings", "glass windows are off" in hypr, hypr)
check("Reduce transparency: no edge light in GTK apps", "nexa_edge rgba(255, 255, 255, 0.00)" in gtk)
check("...and the person's own choices are kept for later",
      applied["glass"] is True and themes.load_settings(home)["glass"] is True
      and abs(themes.load_settings(home)["opacity"] - 0.7) < 0.01, themes.load_settings(home))
check("Hyprland's blur turns off with it", "enabled = false" in accessconf.hypr_conf(accessconf.load(home)))
check("...and stays on without it", "blur" not in accessconf.hypr_conf(accessconf.clean({})))
check("a bad value falls back to off", accessconf.clean({"reduce_transparency": "yes"})["reduce_transparency"] is False)

# --- the bar's glass on Sway (nexa-frost's waybar-frost.css uses this tint)
import re as _re
bar = themes.waybar_css(themes.THEMES["horizon"], 0.84)
m = _re.search(r"@define-color nexa_bar_glass rgba\((\d+), (\d+), (\d+), ([\d.]+)\);", bar)
check("the bar's style names its glass tint", m is not None, bar[:160])
check("...regular glass over the frost (0.72)", m and abs(float(m[4]) - 0.72) < 0.005, m and m[4])
solid = _re.search(r"nexa_bar_glass rgba\([^)]*, ([\d.]+)\)", themes.waybar_css(themes.THEMES["horizon"], 1.0))
check("...solid with Reduce transparency", solid and float(solid[1]) == 1.0, solid and solid[1])
clear = _re.search(r"nexa_bar_glass rgba\([^)]*, ([\d.]+)\)", themes.waybar_css(themes.THEMES["horizon"], 0.62))
check("...the clear glass, if the theme's is clearer", clear and abs(float(clear[1]) - 0.62) < 0.005, clear and clear[1])

# --- a new wallpaper on Sway makes the frost again
from nexa_common import compositor
calls = []
_saved = (compositor.which, compositor._sway, compositor.subprocess.Popen, compositor.shutil.which)
compositor.which = lambda: "sway"
compositor._sway = lambda cmd: calls.append(("sway", cmd)) or True
compositor.subprocess.Popen = lambda argv, **kw: calls.append(("run", argv))
compositor.shutil.which = lambda name: "/usr/local/bin/" + name
try:
    ok = compositor.set_wallpaper("/usr/share/backgrounds/nexaos/wallpaper.png")
finally:
    compositor.which, compositor._sway, compositor.subprocess.Popen, compositor.shutil.which = _saved
check("set_wallpaper on Sway runs nexa-frost for the new wallpaper",
      ok and ("run", ["nexa-frost", "--quiet", "--wallpaper", "/usr/share/backgrounds/nexaos/wallpaper.png"]) in calls, calls)

# --- GTK accepts the stylesheet in every theme (where GTK is installed;
# GTK rejects the whole sheet on one bad property, so this matters)
try:
    import gi
    gi.require_version("Gtk", "3.0")
    gi.require_version("Gdk", "3.0")
    from gi.repository import Gtk
except (ImportError, ValueError):
    Gtk = None
    print("SKIP GTK parse check (no GTK 3 here)")
if Gtk is not None:
    errors = []
    for key, th in themes.THEMES.items():
        for glass, blurred in ((None, False), (0.84, True), (0.94, False)):
            prov = Gtk.CssProvider()
            prov.connect("parsing-error", lambda _p, sec, err: errors.append(f"{key} line {sec.get_start_line() + 1}: {err.message}"))
            try:
                prov.load_from_data((themes.app_palette_css(th, glass, "tinted", blurred)
                                     + design.base_css() + design.global_css()).encode())
            except Exception as e:  # GLib.Error
                errors.append(str(e))
    check("GTK parses the Hexa stylesheet in every theme", not errors, errors[:3])

print(f"\n{len(failures)} failure(s)")
sys.exit(1 if failures else 0)
