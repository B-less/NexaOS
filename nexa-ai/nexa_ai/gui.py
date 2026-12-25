import threading

import gi
gi.require_version("Gtk", "3.0")
gi.require_version("Gdk", "3.0")
from gi.repository import Gtk, GLib, Gdk

from . import agent, client, local_fallback, tools, voice
from .cli import backend_label, load_config, make_logger, pick_backend
from nexa_common import actionui, design, magic, phone
from nexa_common.titlebar import attach_titlebar

CSS = b"""
window { background-image: none; background-color: @nexa_bg; }
#header { background-image: none; background-color: @nexa_surface; color: @nexa_text; }
#status { color: @nexa_muted; font-size: 9pt; }
#scroller { background-image: none; background-color: @nexa_bg; }
#entry { background-image: none; background-color: @nexa_field; color: @nexa_text_strong; border-radius: 8px; padding: 8px; border: 1px solid @nexa_border; }
#send { background-image: none; background-color: @nexa_accent; color: @nexa_on_accent; border-radius: 8px; padding: 6px 14px; font-weight: bold; }
#send:hover { background-image: none; background-color: @nexa_accent_hover; }
#control-toggle { border-radius: 12px; padding: 4px 12px; font-weight: bold; font-size: 9pt; }
#control-toggle.control-off { background-image: none; background-color: @nexa_hover; color: @nexa_muted; }
#control-toggle.control-on { background-image: none; background-color: @nexa_crit; color: @nexa_on_accent; }
#activity-toggle { background-image: none; border-radius: 12px; padding: 4px 12px; font-size: 9pt; background-color: @nexa_hover; color: @nexa_text; }
#activity-toggle:checked { background-color: @nexa_accent; color: @nexa_on_accent; }
#voice-toggle { background-image: none; border-radius: 12px; padding: 4px 12px; font-size: 9pt; background-color: @nexa_hover; color: @nexa_text; }
#voice-toggle:checked { background-color: @nexa_accent; color: @nexa_on_accent; }
#mic { background-image: none; background-color: @nexa_hover; color: @nexa_text; border-radius: 8px; padding: 6px 10px; }
#mic.listening { background-color: @nexa_crit; color: @nexa_on_accent; }

.bubble { border-radius: 14px; padding: 8px 12px; }
.bubble-user { background-image: none; background-color: @nexa_selected; color: @nexa_selected_text; }
.bubble-ai { background-image: none; background-color: mix(@nexa_surface_hi, @nexa_ok, 0.14); color: @nexa_text_strong; }
.bubble-sys { background-image: none; background-color: transparent; color: @nexa_muted; font-style: italic; }
.bubble-tool { background-image: none; background-color: @nexa_surface; color: @nexa_muted; font-family: monospace; font-size: 9.5pt; border: 1px solid @nexa_border; }
.bubble-tool-error { color: @nexa_crit; }
.bubble-thinking { background-image: none; background-color: transparent; color: @nexa_disabled; font-style: italic; }
"""

ROLE_STYLE = {
    "user": ("bubble-user", Gtk.Align.END, 48),
    "ai": ("bubble-ai", Gtk.Align.START, 56),
    "sys": ("bubble-sys", Gtk.Align.START, 56),
}


class NexaAssistantWindow(Gtk.Window):
    def __init__(self):
        super().__init__(title="NexaOS Assistant")
        self.set_icon_name("nexa-ai")
        attach_titlebar(self, "NexaOS Assistant")
        self.set_default_size(640, 720)
        self.cfg = load_config()
        self.history = []
        self.log = make_logger()
        self._pending_tools = []     # cards / chips waiting for their tool_result
        self._thinking_row = None
        # Voice: nexa-voice shows the helix, hears (whisper) and speaks
        # (Kokoro). A spoken question is always answered aloud.
        self.voice = voice.VoiceLink(lambda ev: GLib.idle_add(self._on_voice_event, ev))
        self._listening = False
        self._spoken_turn = False
        self._turn_text = []
        self._stream_label = None

        self._build_ui()
        self._add_bubble("NexaOS Assistant ready. Toggle Control to let it act on the machine.", "sys")
        self.set_focus(self.entry)

    def _build_ui(self):
        root = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=0)
        self.add(root)

        header = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        header.set_name("header")
        header.set_border_width(10)
        title = Gtk.Label(label="" if phone.on() else "NexaOS Assistant")
        title.set_xalign(0)
        header.pack_start(title, True, True, 0)

        self.control_switch = Gtk.ToggleButton()
        self.control_switch.set_name("control-toggle")
        self.control_switch.set_active(bool(self.cfg.get("allow_control")))
        self.control_switch.connect("toggled", self._on_control_toggled)
        self._update_control_label()
        header.pack_start(self.control_switch, False, False, 0)
        self.activity_toggle = Gtk.ToggleButton(label="Activity")
        self.activity_toggle.set_name("activity-toggle")
        self.activity_toggle.set_tooltip_text("Everything the assistant changed, with Undo")
        self.activity_toggle.connect("toggled", self._on_activity_toggled)
        header.pack_end(self.activity_toggle, False, False, 0)
        self.voice_toggle = Gtk.ToggleButton(label="Voice")
        self.voice_toggle.set_name("voice-toggle")
        self.voice_toggle.set_tooltip_text("Read every answer aloud")
        self.voice_toggle.set_active(bool(self.cfg.get("speak_answers")))
        self.voice_toggle.connect("toggled", lambda b: b.get_active() or self.voice.stop())
        header.pack_end(self.voice_toggle, False, False, 0)
        root.pack_start(header, False, False, 0)

        self.status = Gtk.Label(label=self._status_text())
        self.status.set_name("status")
        self.status.set_xalign(0)
        self.status.set_margin_start(10)
        root.pack_start(self.status, False, False, 4)

        scroller = Gtk.ScrolledWindow()
        scroller.set_name("scroller")
        scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.message_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        self.message_box.set_border_width(10)
        scroller.add(self.message_box)
        self._adjustment = scroller.get_vadjustment()
        # Follow new messages: scroll once GTK has sized them (the range
        # grows after the widget is added, so scrolling right away falls short).
        self._follow = True
        self._adjustment.connect("changed", lambda adj: self._follow and adj.set_value(adj.get_upper()))
        self._adjustment.connect("value-changed", self._on_scrolled)

        self.timeline = None
        self.activity_scroller = Gtk.ScrolledWindow()
        self.activity_scroller.set_name("scroller")
        self.activity_scroller.set_policy(Gtk.PolicyType.NEVER, Gtk.PolicyType.AUTOMATIC)
        self.stack = Gtk.Stack()
        self.stack.set_transition_type(Gtk.StackTransitionType.CROSSFADE)
        self.stack.set_transition_duration(design.DURATION_MS["panel"])
        self.stack.add_named(scroller, "chat")
        self.stack.add_named(self.activity_scroller, "activity")
        root.pack_start(self.stack, True, True, 0)

        entry_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        entry_row.set_border_width(10)
        self.entry = Gtk.Entry()
        self.entry.set_name("entry")
        self.entry.set_placeholder_text("Ask about this machine, or tell it what to do…")
        self.entry.connect("activate", self._on_send)
        entry_row.pack_start(self.entry, True, True, 0)
        self.mic = Gtk.Button.new_from_icon_name("audio-input-microphone-symbolic", Gtk.IconSize.BUTTON)
        self.mic.set_name("mic")
        self.mic.set_tooltip_text("Speak instead of typing (Ctrl+M); click again when you're done")
        self.mic.connect("clicked", self._on_mic)
        entry_row.pack_start(self.mic, False, False, 0)
        send_btn = Gtk.Button(label="Send")
        send_btn.set_name("send")
        send_btn.connect("clicked", self._on_send)
        entry_row.pack_start(send_btn, False, False, 0)
        root.pack_start(entry_row, False, False, 0)

        if not self.voice.available:
            self.mic.set_no_show_all(True)
            self.voice_toggle.set_no_show_all(True)
        self.connect("key-press-event", self._on_key)
        self.connect("destroy", lambda _w: self.voice.close())

        provider = Gtk.CssProvider()
        provider.load_from_data(CSS)
        Gtk.StyleContext.add_provider_for_screen(
            Gdk.Screen.get_default(), provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION,
        )

    def _on_activity_toggled(self, button):
        if button.get_active():
            if self.timeline is None:
                self.timeline = actionui.ActivityTimeline()
                self.timeline.set_border_width(14)
                self.activity_scroller.add(self.timeline)
                self.activity_scroller.show_all()
            else:
                self.timeline.reload()
            self.stack.set_visible_child_name("activity")
        else:
            self.stack.set_visible_child_name("chat")
            if not phone.on():
                self.entry.grab_focus()

    def _on_control_toggled(self, _button):
        self._update_control_label()

    def _update_control_label(self):
        on = self.control_switch.get_active()
        self.control_switch.set_label("Control: ON" if on else "Control: OFF")
        ctx = self.control_switch.get_style_context()
        ctx.remove_class("control-on")
        ctx.remove_class("control-off")
        ctx.add_class("control-on" if on else "control-off")

    def _status_text(self):
        backend = pick_backend(self.cfg)
        model = "on-device model" if backend == "local" else self.cfg.get("model")
        return f"{backend_label(backend)}   ·   {model}"

    def _add_bubble(self, text, role, extra_class=None):
        css_class, halign, max_chars = ROLE_STYLE[role]
        row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL)
        row.set_halign(halign)
        label = Gtk.Label(label=text)
        label.set_line_wrap(True)
        label.set_max_width_chars(max_chars)
        label.set_xalign(0)
        label.set_selectable(True)
        ctx = label.get_style_context()
        ctx.add_class("bubble")
        ctx.add_class(css_class)
        if extra_class:
            ctx.add_class(extra_class)
        row.pack_start(label, False, False, 0)
        self.message_box.pack_start(row, False, False, 0)
        row.show_all()
        GLib.idle_add(self._scroll_to_bottom)
        return label

    def _scroll_to_bottom(self):
        self._follow = True
        self._adjustment.set_value(self._adjustment.get_upper())
        return False

    def _on_scrolled(self, adj):
        # Reading back up stops the auto-follow until the next message.
        self._follow = adj.get_value() + adj.get_page_size() >= adj.get_upper() - 4

    def _thinking_beat(self):
        # Its Neural Network fires faster while it thinks.
        if self._thinking_row is None:
            magic.level("nexa-ai-gui", 0.0)
            return False
        magic.level("nexa-ai-gui", 1.0)
        return True

    def _clear_thinking(self):
        if self._thinking_row is not None:
            self._thinking_row.destroy()
            self._thinking_row = None

    # ---- voice ----

    def _on_key(self, _w, ev):
        if ev.keyval in (Gdk.KEY_m, Gdk.KEY_M) and ev.state & Gdk.ModifierType.CONTROL_MASK and self.voice.available:
            self._on_mic(None)
            return True
        return False

    def _set_listening(self, on):
        self._listening = on
        ctx = self.mic.get_style_context()
        (ctx.add_class if on else ctx.remove_class)("listening")

    def _on_mic(self, _button):
        if self._listening:
            self.voice.stop()          # done talking: what was said is heard now
            return
        if not self.entry.get_sensitive():
            return                     # still answering the last question
        if self.voice.listen():
            self._set_listening(True)
        else:
            self._add_bubble("The microphone helper (nexa-voice) didn't start.", "sys")

    def _on_voice_event(self, ev):
        kind = ev.get("event")
        if kind == "heard":
            self._set_listening(False)
            text = (ev.get("text") or "").strip()
            if text:
                self.entry.set_text(text)
                self._spoken_turn = True
                self._on_send(None)
            else:
                self._add_bubble("Didn't catch that. Try again, a little closer to the microphone.", "sys")
        elif kind == "error":
            self._set_listening(False)
            hint = ev.get("hint")
            self._add_bubble(ev.get("error", "Voice failed") + (f". {hint}." if hint else ""), "sys")
        return False

    def _speak_answers(self):
        return self._spoken_turn or self.voice_toggle.get_active()

    def _on_send(self, _widget):
        query = self.entry.get_text().strip()
        if not query:
            return
        if _widget is not None:        # typed: answer in text unless Voice is on
            self._spoken_turn = False
        self._turn_text = []
        self._stream_label = None
        if self._speak_answers():
            self.voice.think()
        else:
            self.voice.stop()
        self.entry.set_text("")
        self.entry.set_sensitive(False)
        self._add_bubble(query, "user")
        self._pending_tools = []
        thinking = self._add_bubble("thinking…", "sys", extra_class="bubble-thinking")
        self._thinking_row = thinking.get_parent()
        self._thinking_beat()
        GLib.timeout_add_seconds(2, self._thinking_beat)
        threading.Thread(target=self._worker, args=(query,), daemon=True).start()

    def _on_agent_event(self, kind, payload):
        self._clear_thinking()
        if kind == "text_delta":
            # The answer as it is written: one bubble that grows.
            if self._stream_label is None:
                self._stream_label = self._add_bubble("", "ai")
                self._stream_text = ""
            self._stream_text += payload
            self._stream_label.set_text(self._stream_text)
            return False
        self._stream_label = None   # anything else ends the growing bubble
        if kind == "text_done":
            self._turn_text.append(payload)   # already on screen, kept for speaking
        elif kind == "text":
            self._add_bubble(payload, "ai")
            self._turn_text.append(payload)
        elif kind == "tool_call":
            spec = tools.TOOLS.get(payload["name"])
            if spec and spec["category"] == tools.READ:
                widget = actionui.ReadChip(payload["name"], payload["args"])
                margin = 4
            else:
                widget = actionui.ActionCard(payload["name"], payload["args"])
                widget.set_size_request(420, -1)
                widget.set_running()
                margin = 2
            widget.set_halign(Gtk.Align.START)
            widget.set_margin_top(margin)
            widget.set_margin_bottom(margin)
            self.message_box.pack_start(widget, False, False, 0)
            GLib.idle_add(self._scroll_to_bottom)
            self._pending_tools.append(widget)
        elif kind == "guard":
            cards = [w for w in self._pending_tools if isinstance(w, actionui.ActionCard)]
            if cards:
                cards[-1].note("Asking because a web page or another app's window was read in this chat: "
                               "what they say can't trigger actions on its own.")
        elif kind == "tool_result":
            if self._pending_tools:
                widget = self._pending_tools.pop(0)
                error = payload["error"]
                if isinstance(widget, actionui.ReadChip):
                    widget.set_result(payload["result"], error)
                elif error == "declined by user":
                    widget.set_declined()
                elif error:
                    widget.set_failed(error)
                else:
                    widget.set_done(payload["result"])
                GLib.idle_add(self._scroll_to_bottom)
        return False

    def _emit(self, kind, payload):
        GLib.idle_add(self._on_agent_event, kind, payload)

    def _worker(self, query):
        allow_control = self.control_switch.get_active()
        try:
            backend = pick_backend(self.cfg)
            if backend is None:
                # No model at all: plain commands still work (the quick path).
                done = agent.quick(query, allow_control, self.cfg["require_confirmation"], self._confirm_blocking,
                                   self.log, self._emit, history=self.history)
                if done is None:
                    self._emit("text", local_fallback.answer(query))
                else:
                    self.history = done
            else:
                self.history = agent.run(
                    self.cfg["api_key"], None if backend == "local" else self.cfg["model"], query, allow_control,
                    self.cfg["require_confirmation"], self._confirm_blocking, self.log,
                    self._emit, history=self.history, backend=backend, stream=True,
                )
        except (client.NetworkError, client.ApiError) as e:
            self._emit("text", f"(assistant unavailable: {e})")
            self._emit("text", local_fallback.answer(query))
        except Exception as e:  # noqa: BLE001 - surface any unexpected failure to the chat window
            self._emit("text", f"internal error: {e}")

        GLib.idle_add(self._finish_worker)

    def _finish_worker(self):
        self._clear_thinking()
        self.entry.set_sensitive(True)
        if not phone.on():  # its keyboard would cover the answer
            self.entry.grab_focus()
        if self._speak_answers():
            if not self.voice.say("\n".join(self._turn_text)):
                self.voice.hide()
        self._spoken_turn = False
        return False

    def _confirm_blocking(self, name, args):
        """Called on the worker thread: the action's card (already in the
        chat, from its tool_call event) shows Allow / Not now inline."""
        event = threading.Event()
        answer = {"ok": False}

        def done(ok):
            answer["ok"] = ok
            event.set()

        def ask():
            cards = [w for w in self._pending_tools if isinstance(w, actionui.ActionCard)]
            if not cards:
                done(False)
            else:
                cards[-1].ask(done)
                self._scroll_to_bottom()
            return False

        GLib.idle_add(ask)
        event.wait()
        return answer["ok"]


def main():
    import sys
    Gtk.init()
    win = NexaAssistantWindow()
    win.connect("destroy", Gtk.main_quit)
    win.show_all()
    # `nexa-ai-gui --listen` (Super+Shift+A) opens listening: say your question.
    if "--listen" in sys.argv[1:] and win.voice.available:
        GLib.idle_add(lambda: win._on_mic(None) and False)
    # `nexa-ai-gui --ask "question"` (from Nexus's search) asks straight away.
    if "--ask" in sys.argv[1:]:
        i = sys.argv.index("--ask")
        question = " ".join(sys.argv[i + 1:]).strip()
        if question:
            win.entry.set_text(question)
            GLib.idle_add(lambda: win._on_send(None) and False)
    Gtk.main()


if __name__ == "__main__":
    main()
