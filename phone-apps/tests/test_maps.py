"""The numbers and words behind Maps, without a screen or internet.
python3 phone-apps/tests/test_maps.py"""
import json
import os
import sys
import tempfile
import time

here = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(here))
tmp = tempfile.mkdtemp()
os.environ.update(XDG_CONFIG_HOME=tmp + "/conf", XDG_CACHE_HOME=tmp + "/cache")
from nexa_maps import world  # noqa: E402

bad = 0


def check(ok, what, got=""):
    global bad
    bad += not ok
    print(("PASS " if ok else "FAIL ") + what + ("" if ok else f"  ({got})"))


def real(name):
    with open(os.path.join(here, "maps", name + ".json")) as f:
        return json.load(f)


x, y = world.flat(5.6037, -0.1870)
check((int(x * 8192), int(y * 8192)) == (4091, 3968), "a place is on the right picture", (x * 8192, y * 8192))
lat, lon = world.round_(x, y)
check(abs(lat - 5.6037) < 1e-9 and abs(lon + 0.1870) < 1e-9, "and back", (lat, lon))
_x, _y, z = world.fit([(5.55, -0.20), (5.65, -0.10)], 360, 400)
check(11 < z < 12.5, "two places both fit", z)
check(world.fit([(5.55, -0.20)] * 2, 360, 400)[2] == 17, "one point isn't zoomed in for ever")
check([round(v, 2) for v in world.iso6709("+0533-00013")] == [5.55, -0.22], "the time zone's city", world.iso6709("+0533-00013"))
check([round(v, 2) for v in world.iso6709("+404251-0740023")] == [40.71, -74.01], "...with seconds too")
p = world.place(real("search")[0])
check(p["name"] == "Osu" and p["where"].startswith("Ringway") and p["box"], "a place that was found", p)
check(world.place({"lat": "x"}) is None and world.place({"lat": "91", "lon": "0", "name": "A"}) is None, "nonsense isn't a place")
world.ask = lambda _u: real("route")
r = world.way(p, p)
check(len(r["line"]) > 50 and r["far"].endswith("km") and "min" in r["long"], "a way", (r["far"], r["long"]))
check(r["steps"][0]["text"].startswith("Start") and r["steps"][-1]["text"].startswith("You are there"), "its steps", r["steps"])


def none(_u):
    return {"code": "NoRoute"}


world.ask = none
try:
    world.way(p, p)
    check(False, "no way is said")
except world.MapError as e:
    check("no way by car" in str(e), "no way is said", e)
for step, want in (({"maneuver": {"type": "turn", "modifier": "left"}, "name": "Oxford Street"}, "Turn left onto Oxford Street"),
                   ({"maneuver": {"type": "roundabout", "exit": 2}, "name": ""}, "At the roundabout take the second exit"),
                   ({"maneuver": {"type": "turn", "modifier": "uturn"}, "name": ""}, "Turn around"),
                   ({"maneuver": {"type": "fork", "modifier": "slight right"}, "name": "N1"}, "Keep slightly right onto N1"),
                   ({"maneuver": {"type": "arrive", "modifier": "left"}}, "You are there, on the left"),
                   ({}, "Go straight on")):
    check(world.say(step)[0] == want, want, world.say(step)[0])
check([world.far(v) for v in (3, 846, 1234, 34567)] == ["10 m", "850 m", "1.2 km", "35 km"], "lengths")
check([world.long(v) for v in (10, 1080, 3600, 5000)] == ["1 min", "18 min", "1 h", "1 h 23 min"], "times", [world.long(v) for v in (10, 1080, 3600, 5000)])
check(world.geo("geo:5.6,-0.18?q=Accra%20Mall")["name"] == "Accra Mall" and world.geo("geo:0,0?q=Osu") == "Osu"
      and world.geo("geo:200,1") is None and world.geo("Osu") == "Osu" and world.geo("geo:") is None, "geo: addresses")
os.makedirs(os.path.dirname(world.kept_file()))
for junk in ("[]", "{", '{"saved": 3, "at": ["a", 1, 2], "start": {"name": 1}}', '{"saved": [{"name": "A"}], "at": [NaN, 1, 2]}'):
    with open(world.kept_file(), "w") as f:
        f.write(junk)
    check(world.load() == {"saved": [], "at": None, "start": None}, f"a damaged file is a new start: {junk}", world.load())
os.makedirs(world.cache() + "/1/1")
for i in range(5):
    with open(f"{world.cache()}/1/1/{i}.png", "wb") as f:
        f.write(b"x" * 100)
    os.utime(f.name, (time.time() - 1000 + i,) * 2)
world.tidy(250)
check(sorted(os.listdir(world.cache() + "/1/1")) == ["3.png", "4.png"], "the oldest pictures go first", os.listdir(world.cache() + "/1/1"))
print("maps: all good" if not bad else f"{bad} FAILED")
sys.exit(bool(bad))
