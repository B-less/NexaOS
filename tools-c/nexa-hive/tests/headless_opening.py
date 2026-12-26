"""No app opens with the on-screen keyboard over it: that waits for a tap in a
text field. The real apps. Run by
scripts/test-hive.sh; screenshots go to $OUT."""
from hivetest import *  # noqa: F401,F403
import hivetest

wait(lambda: len(st()["tiles"]) >= 10)
APPS = [("nexa_files", "file-manager"), ("nexa_settings", "settings-app"), ("nexa_notes", "notes"),
        ("nexa_ai.gui", "nexa-ai"), ("nexa_contacts", "phone-apps"), ("nexa_messages", "phone-apps"),
        ("nexa_phone", "phone-apps"), ("nexa_clock", "phone-apps"), ("nexa_calendar", "phone-apps"),
        ("nexa_weather", "phone-apps")]
running = []
for module, folder in APPS:
    if (os.environ.get("ONLY") or module) != module:
        continue
    was = st().get("front")
    log = open(f"/tmp/{module}.err", "w")
    path = f"/src/common:/src/{folder}:/src/phone-apps:/src/shell"
    running.append(subprocess.Popen(["python3", "-m", module], stderr=log, stdout=log,
                                    env=dict(os.environ, NEXA_PHONE="1", GTK_IM_MODULE="wayland", GSK_RENDERER="cairo", PYTHONPATH=path)))
    if not wait(lambda: st()["front"] and st()["front"] != was, 100):
        check(False, f"{module} opens", open(f"/tmp/{module}.err").read()[-300:].strip())
        continue
    flashes, end = 0, time.time() + 6
    while time.time() < end:
        seen = st().get("keyboard") == 1
        flashes += seen
        time.sleep(0.1)
    check(not seen, f"{module} opens without the keyboard", f"front {st()['front']}")
    if flashes and not seen:
        print(f"     (it was there for {flashes / 10:.1f} s)")
    if seen:
        shot(f"opening-{module}.png")
    if module == "nexa_settings":
        tap(360, 225)  # its search
        up = wait(lambda: st().get("keyboard") == 1, 20)
        time.sleep(1)
        shot("opening-search.png")
        check(up, "and a tap in its search opens the keyboard", f"typing {st().get('typing')}")
for p in running:
    p.kill()
sys.exit(hivetest.end())
