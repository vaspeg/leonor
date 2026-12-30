"""GTK application class and settings for the DeepSeek API key."""
from __future__ import annotations

import gi

gi.require_version("Gtk", "4.0")
from gi.repository import Gio, Gtk  # noqa: E402

from .gfx import Adw, HAS_ADW
from .main_window import MainWindow

from core.paths import APP_DISPLAY_NAME, APP_ID, APP_SUBTITLE, APP_VERSION, config_dir
from deepseek_client import DeepSeekClient


class Application(Gtk.Application):
    """Main GTK application.

    We subclass :class:`Gtk.Application` (which :class:`Adw.Application` merely
    extends) for maximum compatibility: it works both with Libadwaita present
    and with plain GTK4.  The Adw-specific widgets (toolbars, header bars) are
    selected inside the windows themselves based on :data:`HAS_ADW`.
    """

    def __init__(self):
        super().__init__(application_id=APP_ID)

    def do_startup(self):
        # In PyGObject the C vfunc ``startup`` maps to ``do_startup``; chain up
        # explicitly via the class method to avoid signature ambiguity.
        Gtk.Application.do_startup(self)

        # Follow the system's dark/light preference automatically, so the app
        # matches the OS theme (KDE/GNOME/XFCE) without extra UI.
        if HAS_ADW:
            try:
                style = Adw.StyleManager.get_default()
                style.set_color_scheme(Adw.ColorScheme.DEFAULT)
            except Exception:  # noqa: BLE001
                pass

        # Actions for the header/settings menu.
        self.create_action("preferences", self._on_preferences)
        self.create_action("about", self._on_about)
        self.create_action("quit", lambda *_: self.quit())

    def do_activate(self):
        win = self.props.active_window
        if not win:
            win = MainWindow(self)
        win.present()

    def create_action(self, name, callback):
        action = Gio.SimpleAction.new(name, None)
        action.connect("activate", callback)
        self.add_action(action)

    def _on_preferences(self, *args):
        PreferencesDialog(self)

    def _on_about(self, *args):
        about = Gtk.AboutDialog(
            transient_for=self.props.active_window,
            modal=True,
            program_name=f"{APP_DISPLAY_NAME} — {APP_SUBTITLE}",
            version=APP_VERSION,
            comments=(
                "Un asistente para configurar GNU/Linux para la producción "
                "musical: optimización del sistema, gestión de software, "
                "PipeWire y enrutamiento, con asistencia DeepSeek."
            ),
        )
        about.set_authors(["Vicente — músico, productor e ingeniero de sonido"])
        about.show()


class PreferencesDialog(Gtk.Window):
    """Simple dialog to store the DeepSeek API key."""

    def __init__(self, app):
        super().__init__(transient_for=app.props.active_window, modal=True)
        self.set_title("Preferencias")

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        box.set_margin_top(16)
        box.set_margin_bottom(16)
        box.set_margin_start(16)
        box.set_margin_end(16)
        self.set_child(box)

        lbl = Gtk.Label(label="Clave API de DeepSeek")
        lbl.set_xalign(0)
        box.append(lbl)

        self.entry = Gtk.Entry()
        self.entry.set_visibility(False)  # mask the secret
        self.entry.set_text(DeepSeekClient._load_api_key() or "")
        box.append(self.entry)

        note = Gtk.Label(
            label=f"La clave se guarda en {config_dir() / 'config.json'} "
                  "(permisos 0600). Nunca se registra en logs."
        )
        note.set_wrap(True)
        note.set_xalign(0)
        box.append(note)

        buttons = Gtk.Box(spacing=8)
        buttons.set_halign(Gtk.Align.END)
        cancel = Gtk.Button(label="Cancelar")
        cancel.connect("clicked", lambda *_: self.close())
        save = Gtk.Button(label="Guardar")
        save.add_css_class("suggested-action")
        save.connect("clicked", self._on_save)
        buttons.append(cancel)
        buttons.append(save)
        box.append(buttons)

        self.present()

    def _on_save(self, _btn):
        DeepSeekClient.save_api_key(self.entry.get_text().strip())
        self.close()
