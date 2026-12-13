"""The assistant's quick path: plain commands are done at once by
MicroBrain's tiny command model, without the language model; everything
else still goes to the model. Part 1 runs the real nexa-microbrain (when
build/native has it) and checks what reaches the model and what runs;
part 2 checks the rules the quick path shares with the model's actions
(asking first, power, control off, MicroBrain not running)."""
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.join(HERE, "..", "..")
sys.path.insert(0, os.path.join(HERE, ".."))
sys.path.insert(0, os.path.join(REPO, "nexa-ai"))
run_dir = tempfile.mkdtemp()
os.environ["XDG_RUNTIME_DIR"] = run_dir
from nexa_common import brain  # noqa: E402
from nexa_ai import agent  # noqa: E402

fails = 0


def check(ok, what, detail=""):
    global fails
    print(("PASS " if ok else "FAIL ") + what + ("" if ok or not detail else f"  ({detail})"))
    fails += not ok


spawned = []
brain._spawn = lambda argv: spawned.append(argv)
model_calls = []


def fake_model(api_key, model, system, messages, tool_specs, **kw):
    model_calls.append(messages[-1]["content"])
    return {"content": [{"type": "text", "text": "from the model"}], "stop_reason": "end_turn"}


agent.client.create_message = fake_model


def ask(query, allow_control=True, require_confirmation=False, confirm=lambda n, a: True):
    events = []
    model_calls.clear()
    spawned.clear()
    history = agent.run("k", "m", query, allow_control, require_confirmation, confirm,
                        lambda *a, **k: None, lambda kind, p: events.append((kind, p)))
    return events, history


# ---- 1. the real MicroBrain deciding
binary = os.path.join(REPO, "build", "native", "nexa-microbrain")
if not os.access(binary, os.X_OK):
    print("SKIP the real MicroBrain (build it: make native)")
else:
    home = tempfile.mkdtemp()
    for d in ("Downloads", "Documents", "Desktop", "Music", "Pictures", "Videos"):
        os.makedirs(os.path.join(home, d))
    env = dict(os.environ, HOME=home, XDG_RUNTIME_DIR=run_dir)
    proc = subprocess.Popen([binary, "serve"], env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        for _ in range(50):
            if os.path.exists(brain.sock_path()):
                break
            time.sleep(0.1)
        t0 = time.time()
        events, history = ask("turn down the volume")
        ms = (time.time() - t0) * 1000
        print(f"MEASURED quick command from question to done: {ms:.0f} ms")
        check(not model_calls, "a plain command never reaches the language model")
        check(spawned == [["wpctl", "set-volume", "-l", "1.0", "@DEFAULT_AUDIO_SINK@", "10%-"]], "it turns the volume down", spawned)
        kinds = [k for k, _ in events]
        check(kinds == ["tool_call", "tool_result", "text"], "an action card, its result, then a line of text", kinds)
        check(events[0][1]["name"] == agent.QUICK and events[0][1]["args"]["title"] == "Turn the volume down",
              "the card says what it does", events[0][1])
        check(history[-1] == {"role": "assistant", "content": "Done."} and history[-2]["content"] == "turn down the volume",
              "the conversation keeps the request and the reply")
        check(ms < 1000, "well under a second", f"{ms:.0f} ms")

        ask("open downloads")
        check(spawned == [["nexa-files", os.path.join(home, "Downloads")]] and not model_calls, "open Downloads: Files opens it")
        for q, where in (("open my home folder", home), ("open desktop", os.path.join(home, "Desktop")),
                         ("open documents", os.path.join(home, "Documents")), ("open my music folder", os.path.join(home, "Music")),
                         ("show my pictures", os.path.join(home, "Pictures")), ("open the photos folder", os.path.join(home, "Pictures")),
                         ("open videos", os.path.join(home, "Videos")), ("open trash", "trash:///"),
                         ("open recent files", "recent:///"), ("show my starred files", "starred:///")):
            ask(q)
            check(spawned == [["nexa-files", where]] and not model_calls, f"{q!r}: Files opens {where.replace(home, '~')}",
                  f"ran={spawned} model={model_calls}")

        for q in ("summarise my downloads folder", "turn the brightness down and mute the sound",
                  "what's the volume", "empty the trash", "write an email to kofi saying i will be late tomorrow",
                  "delete my downloads", "tell me a joke"):
            ask(q)
            check(model_calls == [q] and not spawned, f"to the model: {q!r}", f"model={model_calls} ran={spawned}")

        asked = []
        events, _ = ask("shut down the computer", confirm=lambda n, a: asked.append(a) or False)
        check(len(asked) == 1 and asked[0]["power"] and not spawned and not model_calls,
              "shutting down asks first, even with asking off; declining does nothing", asked)
        check(events[-1] == ("text", "Okay, I left it."), "and says so")
        ask("shut down the computer", allow_control=False)
        check(model_calls == ["shut down the computer"], "with control actions off, power goes to the model (which says no)")

        # ZeroSearch switched off: no quick path.
        subprocess.run([binary, "config", "search", "off"], env=env, capture_output=True)
        ask("turn down the volume")
        check(model_calls == ["turn down the volume"] and not spawned, "ZeroSearch off: everything goes to the model")
    finally:
        proc.terminate()
        proc.wait()
        shutil.rmtree(home, ignore_errors=True)

# ---- 2. the rules, with MicroBrain's answer given
replies = {}
brain.request = lambda cmd, timeout=5, **f: replies[f["query"]] if not isinstance(replies.get(f["query"]), Exception) \
    else (_ for _ in ()).throw(replies[f["query"]])
replies["louder"] = {"ok": True, "route": {"hit": {"title": "Turn the volume up", "subtitle": "Sound",
                                                   "action": {"type": "volume", "delta": 10}, "confirm": False}}}
asked = []
events, _ = ask("louder", require_confirmation=True, confirm=lambda n, a: asked.append(n) or True)
check(asked == [agent.QUICK] and spawned and not model_calls, "with asking first on, it asks, then does it")
events, _ = ask("louder", require_confirmation=True, confirm=lambda n, a: False)
check(not spawned and events[1][1]["error"] == "declined by user", "declined: nothing runs, the card says so")

replies["slow?"] = {"ok": True, "route": {"hit": {"title": "Why is the computer slow?", "action": {"type": "answer", "topic": "slow"}}}}
real_run = brain.run
brain.run = lambda action: "Firefox is using most of the memory."
events, _ = ask("slow?")
check(events == [("text", "Firefox is using most of the memory.")] and not model_calls, "an answer is just said (no card)")
brain.run = lambda action: (_ for _ in ()).throw(brain.BrainError("No answer for that."))
ask("slow?")
check(model_calls == ["slow?"], "no answer here: the model tries")
brain.run = real_run

replies["volume?"] = brain.BrainError("Nexa MicroBrain isn't running.")
ask("volume?")
check(model_calls == ["volume?"], "MicroBrain not running: the model answers")
replies["hm"] = {"ok": True, "route": {"hit": None, "why": "not a command the quick model knows"}}
ask("hm")
check(model_calls == ["hm"], "not a quick command: the model answers")

replies["boom"] = {"ok": True, "route": {"hit": {"title": "Go to layer 9", "action": {"type": "layer", "to": 9}}}}
events, _ = ask("boom")
check(events[1][1]["error"] and events[-1][1].startswith("That didn't work") and not model_calls, "a failing action says why")

shutil.rmtree(run_dir, ignore_errors=True)
print(f"\n{fails} failure(s)")
sys.exit(1 if fails else 0)
