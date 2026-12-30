"""Graphics import shim with a Libadwaita fallback.

The application targets GTK4 + Libadwaita.  On systems where ``gir1.2-adw-1``
is not installed (for example a minimal dev container), we fall back to plain
GTK4 with a hand-rolled window scaffold, so the app still launches and remains
testable instead of crashing at import time.

Everything the rest of the UI needs (``Gtk`` and either ``Adw`` or a minimal
``Adw``-compatible shim) is re-exported from here.
"""
from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gio, Gtk  # noqa: E402,F401

try:
    gi.require_version("Adw", "1")
    from gi.repository import Adw  # noqa: F401
    HAS_ADW = True
except (ValueError, ImportError):
    HAS_ADW = False

    class _AdwShim:  # minimal fallback so the app still runs without libadwaita
        """Tiny drop-in for the subset of Adw we use."""

        class Application:
            def __init__(self, *a, **k):
                self._app = Gtk.Application(*a, **k)

            def connect(self, *a, **k):
                return self._app.connect(*a, **k)

            def run(self, *a, **k):
                return self._app.run(*a, **k)

            def add_window(self, win):
                self._app.add_window(win)

            def get_active_window(self):
                return self._app.get_active_window()

            def hold(self):
                self._app.hold()

            def release(self):
                self._app.release()

        class ApplicationWindow(Gtk.ApplicationWindow):
            pass

        class ToolbarView(Gtk.Box):
            def set_content(self, w):
                self.append(w)

        class HeaderBar(Gtk.HeaderBar):
            pass

        class StatusPage(Gtk.Box):
            def __init__(self, **k):
                super().__init__(orientation=Gtk.Orientation.VERTICAL, spacing=12)
                self._title = k.get("title", "")
                self._desc = k.get("description", "")

            def set_title(self, t):
                self._title = t

            def set_description(self, d):
                self._desc = d

        class PreferencesWindow(Gtk.Window):
            pass

        class AboutWindow(Gtk.Window):
            pass

        class ActionRow(Gtk.ListBoxRow):
            def set_title(self, t):
                pass

        class PreferencesGroup(Gtk.ListBox):
            pass

        class ComboRow(Gtk.ListBoxRow):
            pass

        class Toast(Gtk.Label):
            pass

        class ToastOverlay(Gtk.Overlay):
            def add_toast(self, toast):
                pass

    Adw = _AdwShim  # type: ignore


def add_app_menu(header):
    """Attach the application menu (Preferencias / Acerca de / Salir).

    The actions live on the Gtk.Application as ``app.preferences``,
    ``app.about`` and ``app.quit``.  Exposing them in every window's header
    makes the settings (e.g. the DeepSeek API key) reachable from anywhere.
    """
    menu = Gio.Menu()
    menu.append("Preferencias", "app.preferences")
    menu.append("Acerca de", "app.about")
    menu.append("Salir", "app.quit")
    btn = Gtk.MenuButton()
    btn.set_icon_name("open-menu-symbolic")
    btn.set_tooltip_text("Menú")
    btn.set_menu_model(menu)
    header.pack_end(btn)
    return btn


def is_dark_theme() -> bool:
    """Return True if the system prefers a dark color scheme.

    Uses Libadwaita's StyleManager when available (which follows the desktop's
    color-scheme setting), falling back to the GtkSettings ``gtk-application-
    prefer-dark-theme`` key otherwise.
    """
    if HAS_ADW:
        try:
            from gi.repository import Adw as _Adw  # noqa: F811

            style = _Adw.StyleManager.get_default()
            return style.get_dark()
        except Exception:
            pass
    try:
        settings = Gtk.Settings.get_default()
        return bool(settings.get_property("gtk-application-prefer-dark-theme"))
    except Exception:
        return True


__all__ = ["Gtk", "Adw", "Gio", "HAS_ADW", "is_dark_theme", "add_app_menu"]
