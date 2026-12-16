"""Tests for the NexaOS UI Designer approval gate. Run with python3 common/tests/test_ui_designer.py."""
import os
import struct
import sys
import tempfile

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), "nexa-ai"))
from nexa_ai.ui_designer import DesignError, DesignState, DesignSession, RenderEvidence


def check(name, fn):
    try:
        fn()
        print("PASS " + name)
    except Exception as exc:
        print("FAIL {}: {}".format(name, exc))
        raise


def png(path):
    with open(path, "wb") as f:
        f.write(b"\\x89PNG\\r\\n\\x1a\\n" + struct.pack(">I", 13) + b"IHDR"
                + struct.pack(">II", 640, 480) + b"\\x08\\x02\\x00\\x00\\x00")


def run():
    with tempfile.TemporaryDirectory() as tmp:
        shot = os.path.join(tmp, "preview.png")
        png(shot)
        session = DesignSession("Create a settings panel", tmp, {"files": ["settings.ui"]})
        check("cannot approve before render", lambda: expect_error(lambda: session.approve()))
        check("cannot apply before approval", lambda: expect_error(lambda: session.apply(lambda p: {"ok": True})))
        bad = RenderEvidence(shot, "mockup", "Preview")
        check("mockup is not accepted as live render", lambda: expect_error(lambda: session.attach_preview(bad)))
        good = RenderEvidence(shot, "gtk-live", "Nexa Settings")
        session.attach_preview(good)
        check("preview state is ready", lambda: assert_equal(session.state, DesignState.PREVIEW_READY))
        session.approve("Looks good")
        check("approval unlocks apply", lambda: assert_equal(session.apply(lambda p: {"written": p["files"]})["written"], ["settings.ui"]))
        check("implementation state is distinct", lambda: assert_equal(session.state, DesignState.IMPLEMENTED))
        session.record_implementation_render(good)
        check("final live render verifies implementation", lambda: assert_equal(session.state, DesignState.VERIFIED))
        session2 = DesignSession("New panel", tmp, {})
        session2.attach_preview(good)
        session2.request_changes("Make the sidebar collapsible")
        check("revision clears prior preview and approval", lambda: assert_equal((session2.state, session2.preview, session2.revision), (DesignState.DRAFT, None, 2)))
        check("revision cannot reuse old approval", lambda: expect_error(lambda: session2.apply(lambda p: {"ok": True})))


def expect_error(fn):
    try:
        fn()
    except DesignError:
        return
    raise AssertionError("expected DesignError")


def assert_equal(actual, expected):
    if actual != expected:
        raise AssertionError("{} != {}".format(actual, expected))


if __name__ == "__main__":
    run()
