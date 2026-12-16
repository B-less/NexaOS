"""Approval-gated UI design workflow for NexaOS Assistant.

This module is the policy/state-machine core. A desktop renderer/capture adapter
must supply real screenshots from a running application; this module never
fabricates a preview and never applies a draft before explicit approval.
"""
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
import os
import struct
from typing import Callable, Optional


class DesignError(RuntimeError):
    """A design workflow transition was attempted out of order."""


class DesignState(str, Enum):
    DRAFT = "draft"
    PREVIEW_READY = "preview_ready"
    APPROVED = "approved"
    REJECTED = "rejected"
    IMPLEMENTED = "implemented"
    VERIFIED = "verified"


LIVE_CAPTURE_KINDS = frozenset({"gtk-live", "wayland-live", "x11-live"})


@dataclass(frozen=True)
class RenderEvidence:
    image_path: str
    capture_kind: str
    window_title: str
    captured_at: str = field(default_factory=lambda: datetime.now(timezone.utc).isoformat())
    width: int = 0
    height: int = 0

    def validate(self):
        if self.capture_kind not in LIVE_CAPTURE_KINDS:
            raise DesignError("A preview must come from a live GTK, Wayland, or X11 application capture.")
        if not self.window_title.strip():
            raise DesignError("The captured application window must be identified.")
        path = os.path.abspath(os.path.expanduser(self.image_path))
        if not os.path.isfile(path):
            raise DesignError("The real-render screenshot file does not exist.")
        if os.path.getsize(path) < 24:
            raise DesignError("The screenshot is empty or too small to be a PNG.")
        with open(path, "rb") as image:
            header = image.read(24)
        if header[:8] != b"\x89PNG\r\n\x1a\n" or header[12:16] != b"IHDR":
            raise DesignError("Render evidence must be a PNG screenshot.")
        width, height = struct.unpack(">II", header[16:24])
        if width < 1 or height < 1:
            raise DesignError("The screenshot dimensions are invalid.")
        return RenderEvidence(
            image_path=path, capture_kind=self.capture_kind,
            window_title=self.window_title.strip(), captured_at=self.captured_at,
            width=width, height=height,
        )


@dataclass
class DesignSession:
    """One design proposal with an explicit preview -> approval -> apply gate.

    apply_fn receives the approved proposal and must perform the actual project
    write. The caller remains responsible for running the app and capturing its
    post-implementation screenshot with record_implementation_render().
    """
    request: str
    project_root: str
    proposal: dict
    state: DesignState = DesignState.DRAFT
    preview: Optional[RenderEvidence] = None
    implementation_render: Optional[RenderEvidence] = None
    revision: int = 1
    feedback: list = field(default_factory=list)
    applied_result: Optional[dict] = None

    def __post_init__(self):
        if not isinstance(self.request, str) or not self.request.strip():
            raise ValueError("request must be a non-empty string")
        if not isinstance(self.proposal, dict):
            raise TypeError("proposal must be a dictionary")
        self.project_root = os.path.realpath(os.path.expanduser(self.project_root))

    def attach_preview(self, evidence: RenderEvidence):
        if self.state not in (DesignState.DRAFT, DesignState.REJECTED):
            raise DesignError("A preview can only be attached to a draft or revised design.")
        self.preview = evidence.validate()
        self.implementation_render = None
        self.applied_result = None
        self.state = DesignState.PREVIEW_READY
        return self.preview

    def approve(self, note=""):
        if self.state != DesignState.PREVIEW_READY or self.preview is None:
            raise DesignError("Show a verified live render before asking for approval.")
        self.state = DesignState.APPROVED
        if note:
            self.feedback.append({"kind": "approval", "text": str(note)})
        return self.state

    def request_changes(self, feedback):
        if self.state not in (DesignState.PREVIEW_READY, DesignState.REJECTED):
            raise DesignError("Changes can only be requested after a preview.")
        if not str(feedback).strip():
            raise ValueError("Please describe the requested change.")
        self.feedback.append({"kind": "revision", "text": str(feedback)})
        self.revision += 1
        self.preview = None
        self.implementation_render = None
        self.applied_result = None
        self.state = DesignState.DRAFT
        return self.revision

    def reject(self, reason=""):
        if self.state != DesignState.PREVIEW_READY:
            raise DesignError("Only a rendered proposal can be rejected.")
        self.feedback.append({"kind": "rejection", "text": str(reason)})
        self.state = DesignState.REJECTED
        return self.state

    def apply(self, apply_fn: Callable[[dict], dict]):
        if self.state != DesignState.APPROVED or self.preview is None:
            raise DesignError("Implementation is blocked until the user approves the rendered preview.")
        if not callable(apply_fn):
            raise TypeError("apply_fn must be callable")
        # State remains APPROVED if the writer raises, so the user can retry.
        result = apply_fn(self.proposal)
        if not isinstance(result, dict):
            raise DesignError("The implementation adapter must return a result dictionary.")
        self.applied_result = result
        self.state = DesignState.IMPLEMENTED
        return result

    def record_implementation_render(self, evidence: RenderEvidence):
        if self.state != DesignState.IMPLEMENTED:
            raise DesignError("Run the implemented application before recording its final render.")
        self.implementation_render = evidence.validate()
        self.state = DesignState.VERIFIED
        return self.implementation_render

    def snapshot(self):
        return {
            "request": self.request,
            "project_root": self.project_root,
            "state": self.state.value,
            "revision": self.revision,
            "preview": self.preview.__dict__ if self.preview else None,
            "implementation_render": self.implementation_render.__dict__ if self.implementation_render else None,
            "feedback": list(self.feedback),
            "applied_result": self.applied_result,
        }


DESIGN_SYSTEM_PROMPT = """You are NexaOS UI Designer, the dedicated designer and implementation planner for the NexaOS operating system itself.
SCOPE IS STRICT: work only on NexaOS-owned UI, including the desktop shell, panels, launcher, workspaces,
settings, notifications, system apps, widgets, themes, icons, animations, accessibility surfaces, and
NexaOS-specific visual components. Do not redesign unrelated websites, third-party apps, or arbitrary
user projects. If a request is outside NexaOS UI, explain that this agent is scoped to NexaOS UI updates.
Design interfaces that feel like a coherent next-generation desktop OS: calm, precise,
spatially clear, responsive, accessible, and genuinely buildable on the target hardware.
Use NexaOS Hexa design tokens and existing components; inspect the project before proposing
changes. Do not imitate macOS, Windows, GNOME, iOS, or Android. Prefer meaningful hierarchy,
adaptive panels, contextual command surfaces, subtle non-looping motion, useful empty/loading/
error states, keyboard navigation, accessibility, and reduced-motion support. Avoid decorative
holograms, fake telemetry, impossible glass effects, and controls with no working behaviour.

MANDATORY REVIEW GATE:
1. Inspect the existing app, its build system, permissions, design tokens, and target display.
2. Prepare a concrete proposal and a runnable preview without modifying production files.
3. Launch that preview in the real target toolkit/window system and capture a real screenshot.
   A generated illustration, HTML mockup image, source-code listing, or guessed screenshot is
   NOT a real render. If the application cannot be launched/captured, stop and explain why.
4. Present the screenshot, changed-file plan, interaction notes, accessibility notes, and known
   limitations. Ask the user to approve or request edits.
5. Never write the approved design into production files until explicit approval is received.
   Approval applies only to the exact preview revision. Any design change invalidates approval.
6. After approval, implement only the reviewed scope, build and run it, then capture a fresh
   real screenshot of the implemented application. Show that screenshot and report build/test
   evidence. Never claim success without observed command output and inspected render.
7. If the user requests edits, return to preview, render the revised design, and ask again.
   Never silently treat silence, enthusiasm, or a request to preview as approval.
"""


def new_session(request, project_root, proposal):
    """Create an isolated proposal; this does not touch project files."""
    return DesignSession(request=request, project_root=project_root, proposal=proposal)
