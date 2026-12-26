"""Where things are: the map's pictures, places by name and the way between
two, from OpenStreetMap's own servers and OSRM's. They are run by volunteers
and shared by everyone, so this keeps to their rules: every picture is kept
for a week or more, two are asked for at a time and only those on the screen,
places are looked up when asked and not while typing, and the map says whose
it is. No window here (tests: phone-apps/tests/test_maps.py)."""
import json
import math
import os
import queue
import threading
import time
import urllib.error
import urllib.parse
import urllib.request

TILES = os.environ.get("NEXA_MAPS_TILES", "https://tile.openstreetmap.org/{z}/{x}/{y}.png")
PLACES = os.environ.get("NEXA_MAPS_PLACES", "https://nominatim.openstreetmap.org")
ROUTES = os.environ.get("NEXA_MAPS_ROUTES", "https://router.project-osrm.org")
AGENT = os.environ.get("NEXA_MAPS_AGENT", "NexaMaps/1.0")
WHOSE = "© OpenStreetMap contributors"
LAST = 19               # the closest the map goes
KEEP = 7 * 86400        # a picture isn't asked for again before
ROOM = 150_000_000      # bytes of pictures kept
NOBODY = "No internet right now."


class MapError(Exception):
    """Something to tell the person."""


# -- the round world on a flat square, 0 to 1 both ways

def flat(lat, lon):
    lat = max(-85.05, min(85.05, lat))
    return (lon + 180) / 360, (1 - math.asinh(math.tan(math.radians(lat))) / math.pi) / 2


def round_(x, y):
    return math.degrees(math.atan(math.sinh(math.pi * (1 - 2 * y)))), (x % 1) * 360 - 180


def fit(points, w, h, most=17):
    """The middle and the zoom that show all these (lat, lon) in w × h."""
    xy = [flat(*p) for p in points]
    x0, x1 = min(p[0] for p in xy), max(p[0] for p in xy)
    y0, y1 = min(p[1] for p in xy), max(p[1] for p in xy)
    room = min(w / max(x1 - x0, 1e-9), h / max(y1 - y0, 1e-9)) / 256
    return (x0 + x1) / 2, (y0 + y1) / 2, max(1.0, min(most, math.log2(max(room, 2))))


def zone_place(table="/usr/share/zoneinfo/zone.tab", link="/etc/localtime"):
    """The city this computer's clock is set to: (lat, lon), or None."""
    try:
        zone = os.path.realpath(link).split("zoneinfo/")[-1]
        with open(table) as f:
            for line in f:
                part = line.rstrip("\n").split("\t")
                if len(part) > 2 and part[2] == zone:
                    return iso6709(part[1])
    except OSError:
        pass
    return None


def iso6709(text):
    """+0533-00013 as degrees."""
    cut = max(text.rfind("+"), text.rfind("-"))
    out = []
    for t, whole in ((text[:cut], 2), (text[cut:], 3)):
        n = t[1:]
        v = int(n[:whole]) + int(n[whole:whole + 2] or 0) / 60 + int(n[whole + 2:] or 0) / 3600
        out.append(-v if t[0] == "-" else v)
    return tuple(out)


# -- asking

def fetch(url, seconds=15, most=8_000_000):
    req = urllib.request.Request(url, headers={"User-Agent": AGENT})
    try:
        with urllib.request.urlopen(req, timeout=seconds) as r:
            got = r.read(most + 1)
    except urllib.error.HTTPError as e:
        raise MapError("The map service is busy. Try again in a moment." if e.code in (403, 429, 503) else f"The map service said no ({e.code}).") from None
    except (OSError, ValueError):
        raise MapError(NOBODY) from None
    if len(got) > most:
        raise MapError("The map service sent too much.")
    return got


def ask(url):
    try:
        return json.loads(fetch(url))
    except ValueError:
        raise MapError("The map service sent something unexpected.") from None


def language():
    lang = (os.environ.get("LANG") or "en").split(".")[0].replace("_", "-")
    return "en" if lang in ("C", "POSIX", "") else f"{lang},en;q=0.5"


def place(got):
    """One of Nominatim's answers as a place of ours; None when it isn't one."""
    try:
        whole = str(got.get("display_name") or "")
        name = str(got.get("name") or "") or ", ".join(whole.split(", ")[:2])
        rest = whole[len(name):].lstrip(", ") if whole.startswith(name) else whole
        out = {"name": name[:120], "where": rest[:300], "lat": float(got["lat"]), "lon": float(got["lon"])}
        if not (-90 <= out["lat"] <= 90 and -180 <= out["lon"] <= 180) or not name:
            return None
        box = [float(v) for v in got.get("boundingbox") or []]
        if len(box) == 4 and all(math.isfinite(v) for v in box):
            out["box"] = [[box[0], box[2]], [box[1], box[3]]]
        return out
    except (KeyError, TypeError, ValueError, AttributeError):
        return None


def find(words, near=None):
    """Places with this name, those nearby first when `near` (lat, lon) is known."""
    q = {"q": words[:200], "format": "jsonv2", "limit": 10, "accept-language": language()}
    if near:
        lat, lon = near
        q["viewbox"] = f"{lon - 0.6:.3f},{lat + 0.6:.3f},{lon + 0.6:.3f},{lat - 0.6:.3f}"
    got = ask(f"{PLACES}/search?{urllib.parse.urlencode(q)}")
    return [p for p in map(place, got if isinstance(got, list) else []) if p]


def what_is(lat, lon):
    """What is at a point; the point itself when nothing has a name there."""
    spot = {"name": "This spot", "where": f"{lat:.5f}, {lon:.5f}", "lat": lat, "lon": lon}
    got = ask(f"{PLACES}/reverse?{urllib.parse.urlencode({'lat': f'{lat:.6f}', 'lon': f'{lon:.6f}', 'format': 'jsonv2', 'accept-language': language()})}")
    p = place(got) if isinstance(got, dict) else None
    return {**spot, "name": p["name"], "where": p["where"]} if p else spot


TURNS = {"left": "left", "right": "right", "slight left": "slightly left", "slight right": "slightly right",
         "sharp left": "sharp left", "sharp right": "sharp right", "straight": "straight on", "uturn": "around"}
NTH = {1: "first", 2: "second", 3: "third", 4: "fourth", 5: "fifth"}


def say(step):
    """One of OSRM's steps in words: (what to do, icon)."""
    m = step.get("maneuver") or {}
    kind, way, road = m.get("type") or "", TURNS.get(m.get("modifier") or "", ""), str(step.get("name") or "")[:80]
    icon = "go-previous-symbolic" if "left" in way else "go-next-symbolic" if "right" in way else "go-up-symbolic"
    onto = f" onto {road}" if road else ""
    if kind == "depart":
        return (f"Start on {road}" if road else "Start"), "go-up-symbolic"
    if kind == "arrive":
        return ("You are there" + (f", on the {way}" if way in ("left", "right") else "")), "find-location-symbolic"
    if kind in ("roundabout", "rotary", "roundabout turn", "exit roundabout", "exit rotary"):
        n = m.get("exit")
        return (f"At the roundabout take the {NTH.get(n, str(n) + 'th')} exit{onto}" if isinstance(n, int) and kind[:4] != "exit" else f"Leave the roundabout{onto}"), "view-refresh-symbolic"
    if way == "around":
        return f"Turn around{onto}", icon
    if kind in ("merge", "on ramp", "off ramp", "fork"):
        return ({"merge": "Merge", "on ramp": "Take the slip road", "off ramp": "Take the exit", "fork": "Keep"}[kind] + (f" {way}" if way else "") + onto), icon
    if way == "straight on" or kind == "new name" or not way:
        return (f"Go on{onto}" if road else "Go straight on"), "go-up-symbolic"
    return f"Turn {way}{onto}", icon


def far(metres):
    if metres < 1000:
        return f"{max(10, round(metres / 10) * 10)} m"
    return f"{metres / 1000:.1f} km" if metres < 20000 else f"{metres / 1000:.0f} km"


def long(seconds):
    m = max(1, round(seconds / 60))
    return f"{m} min" if m < 60 else f"{m // 60} h {m % 60} min" if m % 60 else f"{m // 60} h"


def way(a, b):
    """By car from place a to b: its line, length, time and steps."""
    url = f"{ROUTES}/route/v1/driving/{a['lon']:.6f},{a['lat']:.6f};{b['lon']:.6f},{b['lat']:.6f}?overview=full&geometries=geojson&steps=true"
    try:
        got = ask(url)
    except MapError as e:
        raise MapError("There is no way by car between these." if "(400)" in str(e) else str(e)) from None
    try:
        r = got["routes"][0]
        line = [(float(lat), float(lon)) for lon, lat in r["geometry"]["coordinates"]]
        steps = []
        for leg in r["legs"]:
            for s in leg["steps"]:
                text, icon = say(s)
                if text.startswith("Leave the roundabout") and steps and "roundabout" in steps[-1]["text"]:
                    steps[-1]["m"] += s["distance"]  # said already: the second exit
                    continue
                lon, lat = s["maneuver"]["location"]
                steps.append({"text": text, "icon": icon, "m": s["distance"], "lat": float(lat), "lon": float(lon)})
        for s in steps:
            s["far"] = far(s["m"]) if s["m"] else ""
        if len(line) < 2:
            raise ValueError
        return {"line": line, "far": far(r["distance"]), "long": long(r["duration"]), "steps": steps}
    except (KeyError, IndexError, TypeError, ValueError):
        raise MapError("There is no way by car between these.") from None


def geo(uri):
    """geo:5.6,-0.18?q=Accra (what other apps open): a place, words, or None."""
    if not uri.startswith("geo:"):
        return uri.strip() or None
    at, _, more = uri[4:].partition("?")
    q = urllib.parse.parse_qs(more).get("q", [""])[0].strip()
    try:
        lat, lon = (float(v) for v in at.split(";")[0].split(",")[:2])
    except ValueError:
        return q or None
    if q and (lat, lon) == (0, 0):
        return q
    if not (-90 <= lat <= 90 and -180 <= lon <= 180):
        return None
    return {"name": q or "This spot", "where": f"{lat:.5f}, {lon:.5f}", "lat": lat, "lon": lon}


# -- the pictures

def cache():
    return os.path.join(os.environ.get("XDG_CACHE_HOME") or os.path.expanduser("~/.cache"), "nexa", "maps")


class Pictures:
    """The map's squares: from the disk, or asked for by two threads. ready(key,
    path) is called on a thread; stop(problem or None) when asking fails or
    works again."""

    def __init__(self, ready, state=lambda problem: None):
        self.ready, self.state = ready, state
        self.wanted, self.busy, self.failed = [], set(), {}
        self.lock, self.go = threading.Lock(), threading.Event()
        self.jobs = queue.Queue()
        for _ in range(2):
            threading.Thread(target=self._work, daemon=True).start()
        threading.Thread(target=tidy, daemon=True).start()

    def path(self, key):
        return os.path.join(cache(), *map(str, key[:2]), f"{key[2]}.png")

    def old(self, key):
        """Kept so long that it is time to ask again (it is shown until then)."""
        try:
            return time.time() - os.stat(self.path(key)).st_mtime > KEEP
        except OSError:
            return True

    def want(self, keys):
        """What is on the screen now, the middle first; the rest is forgotten."""
        with self.lock:
            now = time.time()
            self.wanted = [k for k in keys[:60] if k not in self.busy and now - self.failed.get(k, 0) > 15]
            for _ in self.wanted:
                self.jobs.put(1)

    def _work(self):
        while True:
            self.jobs.get()
            with self.lock:
                if not self.wanted:
                    continue
                key = self.wanted.pop(0)
                self.busy.add(key)
            path = self.path(key)
            try:
                got = fetch(TILES.format(z=key[0], x=key[1], y=key[2]), most=2_000_000)
                if got[:8] != b"\x89PNG\r\n\x1a\n":
                    raise MapError("The map service sent something unexpected.")
                os.makedirs(os.path.dirname(path), exist_ok=True)
                with open(f"{path}.{threading.get_ident()}", "wb") as f:
                    f.write(got)
                os.replace(f.name, path)
                self.failed.pop(key, None)
                self.ready(key, path)
                self.state(None)
            except MapError as e:
                self.failed[key] = time.time()
                self.state(str(e))
            except OSError:  # a full disk
                self.failed[key] = time.time()
            finally:
                with self.lock:
                    self.busy.discard(key)


def tidy(room=None):
    """The oldest pictures go when there are too many."""
    room = ROOM if room is None else room
    files = []
    for d, _sub, names in os.walk(cache()):
        for n in names:
            try:
                st = os.stat(os.path.join(d, n))
                files.append((st.st_mtime, st.st_size, os.path.join(d, n)))
            except OSError:
                pass
    total = sum(f[1] for f in files)
    for _t, size, path in sorted(files):
        if total <= room:
            break
        try:
            os.unlink(path)
            total -= size
        except OSError:
            pass


# -- what is kept: saved places, and where the map was

def kept_file():
    return os.path.join(os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config"), "nexa", "maps.json")


def good(p):
    try:
        return isinstance(p["name"], str) and isinstance(p["where"], str) and -90 <= p["lat"] <= 90 and -180 <= p["lon"] <= 180
    except (KeyError, TypeError):
        return False


def load():
    try:
        with open(kept_file()) as f:
            got = json.load(f)
    except (OSError, ValueError):
        got = {}
    got = got if isinstance(got, dict) else {}
    saved = got.get("saved")
    at = got.get("at")
    if not (isinstance(at, list) and len(at) == 3 and all(isinstance(v, (int, float)) and math.isfinite(v) for v in at)):
        at = None
    return {"saved": [p for p in (saved if isinstance(saved, list) else []) if good(p)][:500], "at": at,
            "start": got.get("start") if good(got.get("start")) else None}


def save(kept):
    path = kept_file()
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path + ".new", "w") as f:
        json.dump(kept, f, ensure_ascii=False)
    os.chmod(path + ".new", 0o600)  # where somebody goes is their own affair
    os.replace(path + ".new", path)
