"""Run with: python3 common/tests/test_ai_screen.py

Nexa AI working inside app windows: the screen tools' arguments as they go
to nexa-screen (Rust; faked here, it records what it was asked), how their
results read to the model, and the agent's safety rules for them: buttons
about money, messages or deletion always ask, what other apps show is
untrusted, and Super+Escape ends the task with a valid conversation.
The real nexa-screen is tested in a headless Sway (scripts/test-nexa-screen.sh)."""
import json, os, sys, tempfile
HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(os.path.dirname(HERE))
sys.path.insert(0, os.path.dirname(HERE))
sys.path.insert(0, os.path.join(REPO, "nexa-ai"))

failures = []
def check(label, cond, detail=""):
    print(("PASS " if cond else "FAIL ") + label + (f"  [{detail}]" if detail and not cond else ""))
    if not cond: failures.append(label)

tmp = tempfile.mkdtemp()
fake = os.path.join(tmp, "nexa-screen")
seen = os.path.join(tmp, "seen.json")
answer = os.path.join(tmp, "answer.json")
with open(fake, "w") as f:
    f.write(f"""#!/bin/sh
cat > {seen}
cat {answer}
""")
os.chmod(fake, 0o755)

def answers(obj):
    with open(answer, "w") as f:
        json.dump(obj, f)

def last():
    return json.load(open(seen))

from nexa_common import screen
screen.BIN = fake
from nexa_ai import agent, brief, tools

SETTINGS = {"window": {"id": 5, "app_id": "nexa-settings", "title": "Settings"},
            "elements": ['[1] button "Personalization"', '[2] switch "Glass windows" on',
                         '[3] button "Delete account"', '[4] dropdown "Glass look" = "Tinted" options: Clear | Tinted'],
            "text": ["Settings", "Theme"], "cut": False, "ms": 40}

# ---- arguments and results
answers({"ok": True, "result": SETTINGS})
r = tools.run_tool("screen_elements", {"app": "settings"}, False)
check("screen_elements asks nexa-screen for the named app", last() == {"tool": "elements", "args": {"app": "settings"}}, str(last()))
check("Settings is one of NexaOS's own apps: its words are trusted", "untrusted" not in r)
text = brief.for_model("screen_elements", r)
check("the model reads numbered lines, not JSON",
      text.startswith("Settings (nexa-settings, window 5):\n[1] button") and "Text on it: Settings · Theme" in text, text)

answers({"ok": True, "result": dict(SETTINGS, window={"id": 7, "app_id": "nexa-browser", "title": "Shop"})})
check("a web page's words are untrusted", tools.run_tool("screen_elements", {}, False).get("untrusted") is True)
check("no app named: nexa-screen picks the last one used", last() == {"tool": "elements", "args": {}})

answers({"ok": True, "result": SETTINGS})
tools.run_tool("screen_elements", {}, False)
answers({"ok": True, "result": {"pressed": '[2] switch "Glass windows" on', "now": ["off"], "window": SETTINGS["window"]}})
r = tools.run_tool("press_element", {"n": 2}, False)
check("press_element sends the number", last() == {"tool": "press", "args": {"n": 2}})
check("...and the model hears what changed", brief.for_model("press_element", r).startswith(
    'Pressed [2] switch "Glass windows" on; it is now off.'), brief.for_model("press_element", r))
tools.run_tool("choose_option", {"n": 4, "option": "Clear"}, False)
check("choose_option", last() == {"tool": "choose", "args": {"n": 4, "option": "Clear"}})
tools.run_tool("fill_field", {"n": 3, "text": "milk"}, False)
check("fill_field goes as set_text", last() == {"tool": "set_text", "args": {"n": 3, "text": "milk"}})
tools.run_tool("click_on", {"target": "the Sign in button", "app": "browser"}, False)
check("click_on: a description, never coordinates",
      last() == {"tool": "click", "args": {"target": "the Sign in button", "right": False, "double": False, "app": "browser"}}, str(last()))
tools.run_tool("press_keys", {"keys": "ctrl+s"}, False)
check("press_keys", last() == {"tool": "keys", "args": {"keys": "ctrl+s"}})
for name, args in (("press_element", {"n": "2"}), ("press_element", {"n": True}), ("click_on", {"target": " "}),
                   ("set_slider", {"n": 1, "value": "x"}), ("type_text", {"text": ""})):
    try:
        tools.run_tool(name, args, False)
        check(f"{name} {args} is refused before nexa-screen", False)
    except tools.ToolError:
        check(f"{name} {args} is refused before nexa-screen", True)
answers({"ok": False, "error": "the screen is locked; nothing on it can be read or used"})
try:
    tools.run_tool("screen_elements", {}, False)
    check("nexa-screen's refusal is a ToolError", False)
except tools.ToolError as e:
    check("nexa-screen's refusal is a ToolError", "locked" in str(e))

# ---- which actions always ask
answers({"ok": True, "result": SETTINGS})
tools.run_tool("screen_elements", {}, False)
check("an ordinary switch doesn't need a confirmation", not tools.risky("press_element", {"n": 2}))
check("'Delete account' always asks", tools.risky("press_element", {"n": 3}))
check("an element not read in this conversation asks", tools.risky("press_element", {"n": 99}))
check("clicking 'Buy now' by sight asks", tools.risky("click_on", {"target": "the Buy now button"}))
check("clicking 'the search box' doesn't", not tools.risky("click_on", {"target": "the search box"}))
check("pressing Delete asks", tools.risky("press_keys", {"keys": "shift+delete"}))
check("screen_elements (reading) never asks", not tools.risky("screen_elements", {}))

# ---- the safety model adds caution the word list alone would miss
from nexa_common import brain as _brain
_guard_calls = []
def _fake_guard(cmd, timeout=0.5, **f):
    if cmd != "guard":
        raise _brain.BrainError("only guard is faked here")
    _guard_calls.append(f.get("text", ""))
    text = f.get("text", "").lower()
    risky = any(w in text for w in ("rid of", "recycle bin", "place the order", "to everyone"))
    return {"guard": {"risky": risky, "label": "delete" if risky else "safe", "p": 0.97}}
_real_request = _brain.request
_brain.request = _fake_guard
try:
    check("a button the word list misses, the model catches",
          tools.risky("click_on", {"target": "move it to the recycle bin"}) and _guard_calls, str(_guard_calls))
    check("an ordinary target stays un-flagged even after asking the model",
          not tools.risky("click_on", {"target": "the search box"}))
    # Word list still fires on its own, whatever the model says:
    _guard_calls.clear()
    _brain.request = lambda *a, **k: {"guard": {"risky": False, "label": "safe", "p": 0.9}}
    check("the word list alone still asks (model says safe)", tools.risky("click_on", {"target": "the Delete button"}))
    # Model unreachable: fall back to the word list, no crash.
    def _down(*a, **k):
        raise _brain.BrainError("MicroBrain isn't running.")
    _brain.request = _down
    check("model down: an ordinary target is let through", not tools.risky("click_on", {"target": "the next page arrow"}))
    check("model down: the word list still catches 'Buy now'", tools.risky("click_on", {"target": "the Buy now button"}))
finally:
    _brain.request = _real_request

check("every screen tool is known to the on-device model's topics",
      all(t in tools.LOCAL_TOOLS for t in ("screen_elements", "press_element", "choose_option", "fill_field",
                                           "set_slider", "click_on", "type_text", "press_keys")))
check("'turn off glass windows in settings' gives the local model only the app tools (no window or file tools)",
      tools.local_tools_for(["open settings and turn off glass windows"]) == tools.LOCAL_SCREEN
      and len(tools.LOCAL_SCREEN) <= tools.LOCAL_MAX)
check("other questions don't get them", "press_element" not in tools.local_tools_for(["how much space is left?"]))

# ---- the agent loop: a risky press asks even with confirmations off
script = []
agent.client.create_message = lambda *a, **k: script.pop(0)
asked = []
def confirm(name, args):
    asked.append(name)
    return False

def use(i, name, inp):
    return {"type": "tool_use", "id": f"t{i}", "name": name, "input": inp}

answers({"ok": True, "result": SETTINGS})
script[:] = [
    {"content": [use(1, "screen_elements", {})], "stop_reason": "tool_use"},
    {"content": [use(2, "press_element", {"n": 2})], "stop_reason": "tool_use"},
    {"content": [use(3, "press_element", {"n": 3})], "stop_reason": "tool_use"},
    {"content": [{"type": "text", "text": "Done."}], "stop_reason": "end_turn"},
]
msgs = agent.run("k", "m", "turn off glass", False, False, confirm, lambda *a, **k: None, lambda *a: None)
check("with confirmations off, only the risky press asked", asked == ["press_element"] and last()["args"] == {"n": 2}, str(asked))
check("the declined press didn't run, and the model was told", "declined" in msgs[6]["content"][0]["content"], str(msgs[6]))

# ---- untrusted screen text: every action after it asks
asked.clear()
answers({"ok": True, "result": dict(SETTINGS, window={"id": 7, "app_id": "nexa-mail", "title": "Inbox"})})
script[:] = [
    {"content": [use(1, "screen_elements", {})], "stop_reason": "tool_use"},
    {"content": [use(2, "press_element", {"n": 1})], "stop_reason": "tool_use"},
    {"content": [{"type": "text", "text": "ok"}], "stop_reason": "end_turn"},
]
msgs = agent.run("k", "m", "q", False, False, confirm, lambda *a, **k: None, lambda *a: None)
check("after reading a mail window, even a harmless press asks", asked == ["press_element"], str(asked))
check("...and the model is told the window's words are information only",
      msgs[2]["content"][0]["content"].startswith("[Content from the web or another app's window"), msgs[2]["content"][0]["content"][:60])

# ---- Super+Escape: the task ends, every tool call still answered
events = []
answers({"ok": False, "error": "stopped: you pressed Super+Escape. Ask again to continue"})
script[:] = [{"content": [use(1, "press_keys", {"keys": "tab"}), use(2, "press_keys", {"keys": "enter"})], "stop_reason": "tool_use"},
             {"content": [{"type": "text", "text": "should not be reached"}], "stop_reason": "end_turn"}]
msgs = agent.run("k", "m", "q", False, False, lambda *a: True, lambda *a, **k: None, lambda k, p: events.append((k, p)))
results = msgs[-1]["content"]
check("stop: the loop ends at once", len(script) == 1 and ("text", "Stopped: you pressed Super+Escape.") in events, str(events))
check("stop: both tool calls have results, the second not run",
      [r["tool_use_id"] for r in results] == ["t1", "t2"] and "not done" in results[1]["content"], str(results))

# ---- a new request clears an old stop
run = os.path.join(tmp, "run")
os.makedirs(os.path.join(run, "nexa-screen"))
open(os.path.join(run, "nexa-screen", "stopped"), "w").close()
os.environ["XDG_RUNTIME_DIR"] = run
answers({"ok": True, "result": {"stopped": False}})
screen.new_task()
check("a new request resumes after an earlier Super+Escape", last() == {"tool": "resume", "args": {}})
os.remove(os.path.join(run, "nexa-screen", "stopped"))
os.remove(seen)
screen.new_task()
check("...and costs nothing when there was none", not os.path.exists(seen))

print(f"\n{'ALL PASS' if not failures else f'{len(failures)} FAILED'}")
sys.exit(1 if failures else 0)
