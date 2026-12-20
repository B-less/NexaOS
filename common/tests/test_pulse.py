"""Run with: python3 common/tests/test_pulse.py

Nexa Pulse's /proc readers against a fake /proc tree, plus one live read."""
import os, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), "pulse"))
from nexa_pulse import stats

failures = []
def check(label, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + label + (f"  [{detail}]" if detail and not cond else ""))
    if not cond: failures.append(label)

# ---- live /proc: whatever the host is, the readings must be sane
idle, total = stats.cpu_times()
check("live: cpu_times idle <= total", 0 <= idle <= total)
pct, used, tot = stats.memory()
check("live: memory percent in range", 0 <= pct <= 100 and used <= tot)
check("live: this process is listed", any(p["pid"] == os.getpid() for p in stats.processes()))

# ---- fake /proc
root = tempfile.mkdtemp()
def write(rel, text):
    path = os.path.join(root, rel)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    open(path, "w").write(text)

write("stat", "cpu  100 0 50 800 50 0 0 0 0 0\ncpu0 100 0 50 800 50 0 0 0 0 0\n")
write("meminfo", "MemTotal:       8000000 kB\nMemFree:  1000000 kB\nMemAvailable:   6000000 kB\n")
write("net/dev", "Inter-|   Receive\n face |bytes ...\n"
      "    lo: 999 1 0 0 0 0 0 0 999 1 0 0 0 0 0 0\n"
      "  eth0: 1000 10 0 0 0 0 0 0 200 5 0 0 0 0 0 0\n"
      " wlan0: 3000 10 0 0 0 0 0 0 800 5 0 0 0 0 0 0\n")
# A name with spaces and parentheses must not shift the fields.
write("4242/stat", "4242 (Web Content (x)) S 1 4242 4242 0 -1 4194560 0 0 0 0 70 30 0 0 20 0 1 0\n")
write("4242/status", "Name:\tWeb Content\nVmRSS:\t  20480 kB\n")
write("77/stat", "77 (gone")  # half-written: skipped, not a crash
write("self/stat", "not a pid dir")
stats.PROC = root

check("cpu_times: idle includes iowait", stats.cpu_times() == (850, 1000), str(stats.cpu_times()))
check("cpu_percent: half busy", abs(stats.cpu_percent((0, 0), (500, 1000)) - 50) < 1e-9)
check("cpu_percent: no time passed -> no crash", stats.cpu_percent((5, 10), (5, 10)) == 0.0)
check("memory: used = total - available", stats.memory() == (25.0, 1953, 7812), str(stats.memory()))
check("net: loopback excluded, interfaces summed", stats.net_bytes() == (4000, 1000), str(stats.net_bytes()))
procs = stats.processes()
check("processes: odd names parsed, broken entries skipped",
      [(p["pid"], p["name"], p["jiffies"], p["rss_kb"]) for p in procs] == [(4242, "Web Content (x)", 100, 20480)],
      str(procs))
cpu = stats.process_cpu({4242: 50}, procs, 200)
check("process_cpu: share of whole machine", abs(cpu[4242] - 25.0) < 1e-9, str(cpu))
check("process_cpu: new process starts at 0", stats.process_cpu({}, procs, 200)[4242] == 0.0)

write("passwd", "root:x:0:0::/root:/bin/sh\nnexa:x:1000:1000::/home/nexa:/bin/sh\n")
check("usernames: by uid", stats.usernames(os.path.join(root, "passwd")) == {0: "root", 1000: "nexa"})
check("human_bytes", (stats.human_bytes(512), stats.human_bytes(1536), stats.human_bytes(5 * 1024 ** 3))
      == ("512 B", "1.5 KB", "5.0 GB"))

# ---- Startup: nexa-boottime's report
fake = os.path.join(root, "boottime")
write("boottime", '#!/bin/sh\necho \'{"boot":{"total_seconds":12.3,"steps":[]},"history":[],"apps":[]}\'\n')
os.chmod(fake, 0o755)
check("startup: the report is read", (stats.startup((fake,)) or {}).get("boot", {}).get("total_seconds") == 12.3)
write("broken", "#!/bin/sh\necho not json\n")
os.chmod(os.path.join(root, "broken"), 0o755)
check("startup: a broken report is None", stats.startup((os.path.join(root, "broken"),)) is None)
check("startup: no nexa-boottime is None", stats.startup((os.path.join(root, "missing"),)) is None)
check("seconds", (stats.seconds(0.04), stats.seconds(5.234), stats.seconds(None)) == ("0.04 s", "5.2 s", "-"))
check("ms_text", (stats.ms_text(640), stats.ms_text(2400), stats.ms_text(None)) == ("640 ms", "2.4 s", "-"))
check("boot_trend: one boot says nothing", stats.boot_trend([12]) == "")
check("boot_trend: slower", stats.boot_trend([12, 13, 11, 20]).startswith("8.0 s slower than usual"),
      stats.boot_trend([12, 13, 11, 20]))
check("boot_trend: faster", stats.boot_trend([12, 14, 10]).startswith("3.0 s faster"), stats.boot_trend([12, 14, 10]))
check("boot_trend: the same", stats.boot_trend([12, 12.4, 12.2]).startswith("About the same"))
report = {"boot": {"total_seconds": 13.6},
          "history": [{"boot_id": "b2", "total_seconds": 14}, {"boot_id": "b1", "total_seconds": 15}, {"boot_id": "b0"}]}
check("boot_totals: oldest first, this boot last", stats.boot_totals(report, "b3") == [15, 14, 13.6])
report["history"].insert(0, {"boot_id": "b3", "total_seconds": 13.6})
check("boot_totals: this boot once, saved or not", stats.boot_totals(report, "b3") == [15, 14, 13.6])
check("boot_totals: an untimed boot adds nothing", stats.boot_totals({"boot": {}, "history": []}) == [])
check("boot_id: live", len(stats.boot_id()) == 36)


# ---- Graphics (nexa-gpu's readings)
gtx = {"card": "card0", "name": "GeForce GTX 970", "vendor": "NVIDIA", "driver": "nouveau", "primary": True,
       "busy_percent": None, "temperature_c": 54.0, "fan_rpm": 1180.0, "power_w": 38.5,
       "video_decode": False, "video_decode_why": "the open NVIDIA driver can't decode video on this card"}
check("gpu facts: only what the driver gives", stats.gpu_facts(gtx) == ["54 °C", "fan 1180 rpm", "38 W"], str(stats.gpu_facts(gtx)))
check("gpu headline: the temperature when the driver doesn't say how busy", stats.gpu_headline(gtx) == ("54 °C", "temperature", 54.0))
amd = dict(gtx, name="Radeon RX 6600", driver="amdgpu", busy_percent=37.0, busy_source="driver",
           vram_used_mb=1024.0, vram_total_mb=8192.0, clock_mhz=1800.0, clock_max_mhz=2491.0)
check("gpu headline: how busy, when known", stats.gpu_headline(amd)[0] == "37%")
check("gpu facts: memory and clock", "1.0 of 8.0 GB memory" in stats.gpu_facts(amd) and "1800 MHz of 2491" in stats.gpu_facts(amd))
reading = {"cards": [dict(amd, primary=False, card="card1"), gtx], "desktop": "gpu", "apps": []}
check("gpu main: the card the screen is on", stats.gpu_main(reading) is gtx)
on_gpu = {"gpu": {"enabled": True, "using": "gpu", "devices": [{"name": "NVIDIA GeForce GTX 970 (NVK GM204)"}]},
          "running_on": ["NVIDIA GeForce GTX 970 (NVK GM204)"]}
uses = dict((f, (on, how)) for f, on, how in stats.gpu_uses(reading, on_gpu))
check("gpu uses: the desktop on the card", uses["Drawing the desktop and windows"][0])
check("gpu uses: the AI on the card", uses["Nexa AI (chat and seeing the screen)"][0] and "GTX 970" in uses["Nexa AI (chat and seeing the screen)"][1])
check("gpu uses: speech recognition with it", uses["Speech recognition"][0])
u2 = {n: (g, h) for n, g, h in stats.gpu_uses(reading, dict(on_gpu, listen_on="cpu", listen_why="faster on the processor (0.7 s, X 3.1 s)"))}
check("gpu uses: speech recognition where Nexa Mind timed it faster", not u2["Speech recognition"][0] and "faster on the processor" in u2["Speech recognition"][1])
u3 = {n: (g, h) for n, g, h in stats.gpu_uses(reading, dict(on_gpu, listen_on="gpu", listen_why="faster on X (0.2 s, the processor 0.9 s)"))}
check("gpu uses: speech recognition on the card when faster", u3["Speech recognition"][0] and "faster on X" in u3["Speech recognition"][1])
check("gpu uses: no video decoding on nouveau, and why", not uses["Playing videos"][0] and "can't decode" in uses["Playing videos"][1])
check("gpu uses: the voice stays on the processor", not uses["The voice (reading answers aloud)"][0])
off = dict((f, (on, how)) for f, on, how in stats.gpu_uses(dict(reading, desktop="cpu"), {"gpu": {"enabled": False}}))
check("gpu uses: a desktop drawn by the processor, the AI turned off",
      not off["Drawing the desktop and windows"][0] and "turned off" in off["Nexa AI (chat and seeing the screen)"][1])
check("gpu uses: Nexa Mind not running", any("isn't running" in how for _, _, how in stats.gpu_uses(reading, None)))
got = []
check("gpu watch: lines from the reader", stats.gpu_watch(got.append, command=["sh", "-c", 'echo \'{"cards": []}\'; echo junk; echo \'{"cards": [1]}\''])
      and got == [{"cards": []}, {"cards": [1]}], str(got))
check("gpu watch: no reader", stats.gpu_watch(got.append, command=["/nonexistent/nexa-gpu"]) is False)
print(f"\n{len(failures)} failure(s)"); sys.exit(1 if failures else 0)
