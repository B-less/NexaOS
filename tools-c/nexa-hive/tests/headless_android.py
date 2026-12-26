"""Android apps on the phone's home (waydroid.*.desktop, as Waydroid writes
them while an app is installed): their own icons as they are, not on a hexagon.
Run by scripts/test-hive.sh; screenshots go to $OUT."""
import cairo

from hivetest import *  # noqa: F401,F403
import hivetest

GREEN, BLUE = (0.16, 0.72, 0.38), (0.13, 0.42, 0.93)


def icon(path, colour):
    """A round picture with a white mark, as Android saves an app's icon."""
    s = cairo.ImageSurface(cairo.FORMAT_ARGB32, 192, 192)
    c = cairo.Context(s)
    c.arc(96, 96, 96, 0, 6.2832)
    c.set_source_rgb(*colour)
    c.fill()
    c.rectangle(84, 50, 24, 92)
    c.set_source_rgb(1, 1, 1)
    c.fill()
    s.write_to_png(path)


def android(pkg, name, colour):
    icon(f"/tmp/{pkg}.png", colour)
    with open(f"{apps}/waydroid.{pkg}.desktop", "w") as f:
        f.write(f"[Desktop Entry]\nType=Application\nName={name}\nExec=python3 {HERE}/fakeapp.py waydroid.{pkg}\nIcon=/tmp/{pkg}.png\nCategories=X-WayDroid-App;\n")


def pixel(name, x, y):
    s = cairo.ImageSurface.create_from_png(os.path.join(OUT, name))
    i = int(y) * s.get_stride() + int(x) * 4
    b, g, r = bytes(s.get_data()[i:i + 3])
    return r, g, b


def near(got, colour):
    return all(abs(g - 255 * c) < 26 for g, c in zip(got, colour))


wait(lambda: len(st()["tiles"]) >= 10)
before = len(st()["tiles"])
android("org.example.chat", "Example Chat", GREEN)
android("org.example.maps", "Example Maps", BLUE)
with open(f"{apps}/Waydroid.desktop", "w") as f:
    f.write("[Desktop Entry]\nType=Application\nName=Waydroid\nExec=true\n")
check(wait(lambda: len(st()["tiles"]) == before + 2), "an installed Android app comes on the home by itself; Waydroid's own entry doesn't", str((before, len(st()["tiles"]), [t[0] for t in st()["tiles"]][-6:], open("/tmp/hive.err").read()[-300:])))
while tile("waydroid.org.example.chat")[1] > W and st()["scroll"] < st()["scroll_max"]:
    swipe(600, 800, 200, 800)
    time.sleep(0.9)
time.sleep(0.5)
shot("android-1-home.png")
_, x, y, _ = tile("waydroid.org.example.chat")
r = 57  # an icon's, four across
check(near(pixel("android-1-home.png", x - r * 0.5, y), GREEN), "it shows its own icon", str(pixel("android-1-home.png", x - r * 0.5, y)))
check(near(pixel("android-1-home.png", x - r * 0.91, y), GREEN), "as it is, wider than a hexagon would let it be", str(pixel("android-1-home.png", x - r * 0.91, y)))
corner = pixel("android-1-home.png", x - r * 0.8, y - r * 0.8)
check(not near(corner, GREEN), "and nothing of ours around it", str(corner))
tap_tile("waydroid.org.example.chat")
check(wait(lambda: st()["front"] == "waydroid.org.example.chat"), "a tap opens it", st().get("front"))
swipe(360, H - 20, 360, H - 300)
wait(lambda: st()["sheet"] == "open" and st()["pull"] > 0.98)
time.sleep(1.5)
shot("android-2-open.png")
tap(*CELL)
wait(lambda: st()["sheet"] == "closed")
if not st()["front"]:
    tap_tile("waydroid.org.example.chat")
    wait(lambda: st()["front"])
time.sleep(0.8)
swipe(6, 700, 200, 700)
check(wait(lambda: os.path.exists("/tmp/key-waydroid.org.example.chat")), "a swipe from the edge is Android's Back key")
# Android goes by the key's number: a phone's own Back button is 158, 166 to xkb.
got = open("/tmp/key-waydroid.org.example.chat").read()
check(got == "key Back 166\n" and st()["front"] == "waydroid.org.example.chat", "...with the number its button has, once", got)
if st()["front"]:
    tap(*CELL)
check(wait(lambda: not st()["front"]), "the bar goes home", st().get("front"))
time.sleep(0.6)
# Android's own window counts as "Android Apps", which is what opens it.
with open(f"{apps}/nexa-androidapps.desktop", "w") as f:
    f.write(f"[Desktop Entry]\nType=Application\nName=Android Apps\nExec=python3 {HERE}/fakeapp.py Waydroid\nIcon=nexa-androidapps\n")
check(wait(lambda: any(t[0] == "nexa-androidapps" for t in st()["tiles"])), "Android Apps is on the home")
while tile("nexa-androidapps")[1] < 0:  # on the page before
    swipe(200, 800, 600, 800)
    time.sleep(0.9)
tap_tile("nexa-androidapps")
check(wait(lambda: st()["front"] == "waydroid" and tile("nexa-androidapps")[3]), "it opens Android itself, and counts as open", str((st().get("front"), st()["scroll"], tile("nexa-androidapps"), workspaces())) + open("/tmp/hive.err").read()[-300:])
swipe(360, H - 20, 360, H - 300)
wait(lambda: st()["sheet"] == "open" and st()["pull"] > 0.98)
time.sleep(1.5)
shot("android-3-itself.png")
hivetest.end()
sys.exit(hivetest.fails > 0)
