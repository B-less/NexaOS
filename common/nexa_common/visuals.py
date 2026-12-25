"""Reusable GTK 3 visual feedback widgets for NexaOS applications.

The helpers deliberately wrap GTK primitives rather than introducing a new
rendering dependency. Importing this module does not require a running display;
GTK is loaded only when a widget is requested.
"""
import math


def clamp_fraction(value):
    """Return a finite progress fraction in the inclusive range 0..1."""
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("progress value must be a finite number")
    if not math.isfinite(number):
        raise ValueError("progress value must be a finite number")
    return max(0.0, min(1.0, number))


def _gtk():
    """Load GTK lazily so non-UI tools can import the module headlessly."""
    import gi
    if not gi.get_required_version("Gtk"):  # an app on GTK 4 (gtk4compat) loaded it first
        gi.require_version("Gtk", "3.0")
        gi.require_version("Gdk", "3.0")
    from gi.repository import Gtk, GLib
    return Gtk, GLib


def create_progress_bar(fraction=None, text=None, show_text=True):
    """Create a determinate progress bar, or a pulsing bar when fraction=None.

    Use set_progress_bar() to update it. A fraction is clamped to 0..1.
    """
    Gtk, _ = _gtk()
    bar = Gtk.ProgressBar()
    bar.set_show_text(bool(show_text))
    bar.get_style_context().add_class("nexa-progress")
    if fraction is None:
        bar.pulse()
    else:
        bar.set_fraction(clamp_fraction(fraction))
    if text is not None:
        bar.set_text(str(text))
    return bar


def set_progress_bar(bar, fraction=None, text=None):
    """Update a bar created by create_progress_bar(). None means pulse."""
    if fraction is None:
        bar.pulse()
    else:
        bar.set_fraction(clamp_fraction(fraction))
    if text is not None:
        bar.set_text(str(text))
    return bar


def create_spinner(active=False):
    """Create a compact GTK spinner, optionally start it immediately."""
    Gtk, _ = _gtk()
    spinner = Gtk.Spinner()
    spinner.get_style_context().add_class("nexa-spinner")
    if active:
        spinner.start()
    return spinner


def create_meter(value=0, maximum=100, name=None):
    """Create an accessible horizontal LevelBar for resource/status values."""
    Gtk, _ = _gtk()
    maximum = float(maximum)
    if not math.isfinite(maximum) or maximum <= 0:
        raise ValueError("maximum must be a finite number greater than zero")
    meter = Gtk.LevelBar.new_for_interval(0.0, maximum)
    try:
        value = float(value)
    except (TypeError, ValueError, OverflowError):
        raise ValueError("meter value must be a finite number")
    if not math.isfinite(value):
        raise ValueError("meter value must be a finite number")
    meter.set_value(max(0.0, min(maximum, value)))
    meter.set_halign(Gtk.Align.FILL)
    meter.get_style_context().add_class("nexa-meter")
    if name:
        meter.get_accessible().set_name(str(name))
    return meter


class Toast:
    """A small, timed GTK revealer suitable for embedding in a Gtk.Overlay.

    Example:
        toast = Toast()
        overlay.add_overlay(toast.widget)
        toast.show("File saved")
    """

    def __init__(self, timeout_ms=3000, transition_ms=180):
        Gtk, self._glib = _gtk()
        if not isinstance(timeout_ms, int) or isinstance(timeout_ms, bool) or timeout_ms < 0:
            raise ValueError("timeout_ms must be a non-negative integer")
        if not isinstance(transition_ms, int) or isinstance(transition_ms, bool) or transition_ms < 0:
            raise ValueError("transition_ms must be a non-negative integer")
        self.timeout_ms = timeout_ms
        self._source_id = None
        self.widget = Gtk.Revealer()
        self.widget.set_transition_type(Gtk.RevealerTransitionType.SLIDE_DOWN)
        self.widget.set_transition_duration(transition_ms)
        self.widget.set_halign(Gtk.Align.CENTER)
        self.widget.set_valign(Gtk.Align.START)
        self.widget.set_reveal_child(False)
        self.widget.get_style_context().add_class("nexa-toast")
        self.label = Gtk.Label()
        self.label.set_xalign(0.5)
        self.label.set_line_wrap(True)
        self.label.set_max_width_chars(72)
        self.label.get_style_context().add_class("nexa-toast-label")
        self.widget.add(self.label)

    def show(self, message, timeout_ms=None):
        """Display a message and automatically hide it after the timeout."""
        duration = self.timeout_ms if timeout_ms is None else timeout_ms
        if not isinstance(duration, int) or isinstance(duration, bool) or duration < 0:
            raise ValueError("timeout_ms must be a non-negative integer")
        self._cancel_timeout()
        self.label.set_text(str(message))
        self.widget.set_reveal_child(True)
        if duration:
            self._source_id = self._glib.timeout_add(duration, self._timeout_hide)
        return self

    def _timeout_hide(self):
        # The callback is already being dispatched; don't source_remove() it.
        self._source_id = None
        self.widget.set_reveal_child(False)
        return False

    def hide(self):
        """Hide the toast and clear its pending timeout."""
        self._cancel_timeout()
        self.widget.set_reveal_child(False)
        return False

    def destroy(self):
        """Cancel pending work and release the widget."""
        self._cancel_timeout()
        self.widget.destroy()

    def _cancel_timeout(self):
        if self._source_id is not None:
            self._glib.source_remove(self._source_id)
            self._source_id = None


def install_css(screen=None):
    """Install the shared visual-component styles on a Gdk.Screen.

    If screen is omitted, GTK's default screen is used. Returns the provider
    so applications may retain it for their own lifecycle management.
    """
    Gtk, _ = _gtk()
    from gi.repository import Gdk
    screen = screen or Gdk.Screen.get_default()
    if screen is None:
        raise RuntimeError("no GDK screen is available")
    provider = Gtk.CssProvider()
    provider.load_from_data(CSS.encode("utf-8"))
    Gtk.StyleContext.add_provider_for_screen(
        screen, provider, Gtk.STYLE_PROVIDER_PRIORITY_APPLICATION
    )
    return provider


CSS = """
.nexa-progress progress {
    border-radius: 999px;
    min-height: 6px;
}
.nexa-progress trough {
    border-radius: 999px;
    min-height: 6px;
}
.nexa-meter trough,
.nexa-meter block {
    border-radius: 999px;
}
.nexa-toast {
    margin: 12px;
    padding: 9px 15px;
    border-radius: 10px;
    background-color: @theme_bg_color;
    border: 1px solid alpha(@theme_fg_color, 0.18);
}
.nexa-toast-label {
    color: @theme_fg_color;
    padding: 2px 4px;
}
"""
