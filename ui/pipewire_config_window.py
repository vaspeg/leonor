"""PipeWire settings window (sample rate + buffer size/quantum)."""
from __future__ import annotations

from .gfx import Gtk, Adw, HAS_ADW, add_app_menu
from core.pipewire_config import PipeWireConfig


class PipeWireConfigWindow(Adw.ApplicationWindow):  # type: ignore[name-defined]
    def __init__(self, parent):
        super().__init__(application=parent.get_application(), transient_for=parent)
        self.set_default_size(480, 360)
        self.set_title("Configuración de PipeWire")

        self.config = PipeWireConfig()
        current = self.config.current()

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        content.set_margin_top(20)
        content.set_margin_bottom(20)
        content.set_margin_start(20)
        content.set_margin_end(20)

        if HAS_ADW:
            toolbar = Adw.ToolbarView()
            hb = Adw.HeaderBar()
            add_app_menu(hb)
            toolbar.add_top_bar(hb)
            toolbar.set_content(content)
            self.set_content(toolbar)
        else:
            self.set_child(content)

        title = Gtk.Label(label="Ajustes de latencia")
        title.add_css_class("title-1")
        title.set_xalign(0)
        content.append(title)

        # Sample rate dropdown.
        rate_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        rate_lbl = Gtk.Label(label="Frecuencia de muestreo (Sample Rate)")
        rate_lbl.set_xalign(0)
        rate_box.append(rate_lbl)

        self.rate_combo = Gtk.DropDown.new_from_strings(
            [f"{r} Hz" for r in self.config.available_rates()]
        )
        rate_box.append(self.rate_combo)
        content.append(rate_box)

        # Select the current rate (or default).
        current_rate = current["rate"]
        for i, r in enumerate(self.config.available_rates()):
            if r == current_rate:
                self.rate_combo.set_selected(i)
                break

        # Buffer size / quantum slider.
        quantum_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        quantum_lbl = Gtk.Label(label="Tamaño del búfer (Quantum, muestras)")
        quantum_lbl.set_xalign(0)
        quantum_box.append(quantum_lbl)

        self.quantum_scale = Gtk.Scale.new_with_range(
            Gtk.Orientation.HORIZONTAL, 32, 2048, 32
        )
        self.quantum_scale.set_value(current["quantum"])
        self.quantum_scale.set_digits(0)
        # Snap to whole multiples of a step for predictable values.
        self.quantum_scale.add_mark(32, Gtk.PositionType.BOTTOM, "32")
        self.quantum_scale.add_mark(256, Gtk.PositionType.BOTTOM, "256")
        self.quantum_scale.add_mark(512, Gtk.PositionType.BOTTOM, "512")
        self.quantum_scale.add_mark(1024, Gtk.PositionType.BOTTOM, "1024")
        self.quantum_scale.add_mark(2048, Gtk.PositionType.BOTTOM, "2048")
        self.quantum_scale.connect("value-changed", self._update_quantum_label)
        quantum_box.append(self.quantum_scale)

        self.quantum_info = Gtk.Label(label="")
        self.quantum_info.set_xalign(0)
        quantum_box.append(self.quantum_info)
        content.append(quantum_box)

        # Latency hint.
        self._update_quantum_label(self.quantum_scale)

        note = Gtk.Label(
            label="Los cambios se guardan en ~/.config/pipewire/pipewire.conf.d/ y "
                  "~/.config/wireplumber/main.lua.d/ (sobreviven a reinicios)."
        )
        note.set_wrap(True)
        note.set_xalign(0)
        content.append(note)

        # Apply button.
        apply_btn = Gtk.Button(label="Aplicar y guardar")
        apply_btn.add_css_class("suggested-action")
        apply_btn.connect("clicked", self._on_apply)
        content.append(apply_btn)

        self.status = Gtk.Label(label="")
        self.status.set_wrap(True)
        content.append(self.status)

    def _update_quantum_label(self, scale):
        q = int(scale.get_value())
        rate = int(self.config.available_rates()[self.rate_combo.get_selected()])
        latency_ms = (q / rate) * 1000.0
        self.quantum_info.set_text(
            f"Latencia estimada: {latency_ms:.2f} ms  ({q} muestras @ {rate} Hz)"
        )

    def _on_apply(self, _btn):
        rate = int(self.config.available_rates()[self.rate_combo.get_selected()])
        quantum = int(self.quantum_scale.get_value())
        try:
            result = self.config.apply(rate, quantum)
            reload_msg = " Servicio recargado." if result["reloaded"] else " (reinicie PipeWire manualmente)."
            self.status.set_text(
                f"✅ Configuración guardada: {rate} Hz / {quantum} muestras.{reload_msg}"
            )
        except (ValueError, OSError) as exc:
            self.status.set_text(f"❌ Error: {exc}")
