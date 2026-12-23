"""Hexa 2 motion: Hyprland's curves stay fitted to the springs in design.py.
Run: python3 common/tests/test_hexa2_motion.py"""
import os
import re
import sys

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(here))
from nexa_common import design

failures = []


def check(label, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + label + (f"  [{detail}]" if detail and not cond else ""))
    if not cond:
        failures.append(label)


conf_src = open(os.path.join(here, "..", "..", "scripts", "generate-configs.sh")).read()
hypr = conf_src[conf_src.index("<< 'HYPR_EOF'"):conf_src.index("\nHYPR_EOF", conf_src.index("<< 'HYPR_EOF'"))]
curves = {m[0]: tuple(float(v) for v in m[1:]) for m in
          re.findall(r"bezier = (\w+), ([\d.]+), ([\d.]+), ([\d.]+), ([\d.]+)", hypr)}
for name in design.SPRINGS:
    key = "nexa" + name.capitalize()
    fitted, ms = design.spring_bezier(name)
    check(f"Hyprland has the {name} curve", key in curves, sorted(curves))
    if key in curves:
        check(f"{name}: Hyprland's curve is the fitted one", all(abs(a - b) < 0.01 for a, b in zip(curves[key], fitted)),
              f"{curves[key]} vs {fitted}")
        # (the border's colour sweep is slower on purpose, so it isn't counted)
        speeds = [float(m) for m in re.findall(rf"animation = (?!border)\w+, 1, ([\d.]+), {key}\b", hypr)]
        check(f"{name}: used, at its settle time ({ms} ms)", speeds and all(abs(sp * 100 - ms) <= 10 for sp in speeds),
              speeds)
    err = max(abs(design._bezier_y_at(i / 100, *fitted) - design.spring(i / 100 * ms / 1000, **design.SPRINGS[name]))
              for i in range(101))
    check(f"{name}: the curve follows the spring within 5 %", err < 0.05, f"{err:.3f}")
check("closing is quicker than opening",
      re.search(r"windowsOut, 1, ([\d.]+)", hypr) and re.search(r"windowsIn, 1, ([\d.]+)", hypr)
      and float(re.search(r"windowsOut, 1, ([\d.]+)", hypr)[1]) < float(re.search(r"windowsIn, 1, ([\d.]+)", hypr)[1]))
check("menus and pop-ups get glass", "popups = true" in hypr)
check("continuous corners", "rounding_power" in hypr)

print(f"\n{len(failures)} failure(s)")
sys.exit(1 if failures else 0)
