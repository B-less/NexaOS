"""Settings' sentence about where Nexa Mind's models run (mind.runs_on)."""
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
from nexa_common import mind  # noqa: E402

GPU = {"id": "Vulkan0", "name": "AMD Radeon RX 6600 (RADV NAVI23)", "memory_mb": 8176}
cases = [
    ({"threads": 6, "running_on": ["AMD Radeon RX 6600 (RADV NAVI23)"],
      "gpu": {"enabled": True, "checked": True, "devices": [GPU], "failed": None, "using": "gpu"}},
     "Runs on the graphics card (AMD Radeon RX 6600 (RADV NAVI23))."),
    ({"threads": 6, "running_on": [],
      "gpu": {"enabled": True, "checked": True, "devices": [GPU], "failed": None, "using": "gpu"}},
     "Will run on the graphics card (AMD Radeon RX 6600 (RADV NAVI23))."),
    ({"threads": 6, "running_on": [],
      "gpu": {"enabled": True, "checked": True, "devices": [GPU], "failed": "x", "using": "cpu"}},
     "Runs on the processor (6 threads): the graphics card couldn't run the model"),
    ({"threads": 4, "running_on": [],
      "gpu": {"enabled": False, "checked": False, "devices": [], "failed": None, "using": "cpu"}},
     "the graphics card is turned off"),
    ({"threads": 4, "running_on": [],
      "gpu": {"enabled": True, "checked": True, "devices": [], "failed": None, "using": "cpu"}},
     "Runs on the processor (4 threads); no graphics card it can use was found."),
    ({"threads": 4, "running_on": [],
      "gpu": {"enabled": True, "checked": False, "devices": [], "failed": None, "using": "cpu"}},
     "still looking for a graphics card"),
    # An older nexa-mindd without the "gpu" key.
    ({"threads": 4}, "Runs on the processor (4 threads); no graphics card it can use was found."),
]
fails = 0
for st, want in cases:
    got = mind.runs_on(st)
    ok = want in got
    fails += not ok
    print("PASS" if ok else "FAIL", got)
sys.exit(1 if fails else 0)
