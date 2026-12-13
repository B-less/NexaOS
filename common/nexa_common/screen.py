"""Client for nexa-screen, the Rust program that reads app windows and acts
on them for Nexa AI (tools/nexa-screen).

Each call runs /usr/local/bin/nexa-screen once, as the user, with one JSON
request; it answers with one JSON object. It reads a window's buttons and
fields from the accessibility bus and presses them by number, or, for
windows that don't describe themselves, finds a described thing with Nexa
Mind's on-device vision model and clicks it. It refuses on its own while
the screen is locked, after Super+Escape, and for password fields.
Python never touches the screen itself.
"""
import json
import os
import subprocess

BIN = os.environ.get("NEXA_SCREEN_BIN", "/usr/local/bin/nexa-screen")


class ScreenError(Exception):
    pass


def call(tool, args=None, timeout=330):
    # A first look with the vision model can take a minute on a slow CPU.
    try:
        p = subprocess.run([BIN], input=json.dumps({"tool": tool, "args": args or {}}).encode(),
                           capture_output=True, timeout=timeout)
    except FileNotFoundError:
        raise ScreenError("nexa-screen is not installed")
    except subprocess.TimeoutExpired:
        raise ScreenError(f"{tool} took longer than {timeout} s and was stopped")
    try:
        resp = json.loads(p.stdout)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise ScreenError(p.stderr.decode(errors="replace").strip() or f"nexa-screen failed (exit {p.returncode})")
    if not resp.get("ok"):
        raise ScreenError(resp.get("error") or "nexa-screen failed")
    return resp.get("result")


def new_task():
    """A new request from the user: a Super+Escape from an earlier one no
    longer applies, and the first action shows the "using the screen"
    notice again."""
    run = os.environ.get("XDG_RUNTIME_DIR")
    state = os.path.join(run or "", "nexa-screen")
    if run and any(os.path.exists(os.path.join(state, f)) for f in ("stopped", "announced")):
        try:
            call("resume", timeout=10)
        except ScreenError:
            pass


def finish():
    """The request is answered: the border and Nexa's pointer go (when
    they were shown; nothing runs otherwise)."""
    run = os.environ.get("XDG_RUNTIME_DIR")
    if run and os.path.exists(os.path.join(run, "nexa-screen", "presence.sock")):
        try:
            call("done", timeout=10)
        except ScreenError:
            pass
