"""Main application window: a lightweight hub/launcher.

This window is deliberately minimal: it shows four large navigation buttons
("Optimización", "Software", "PipeWire", "Enrutador") and a single status light
(red/amber/green) with a tooltip describing the system's readiness for music
production.  Clicking any button opens the corresponding feature in its own
window, keeping the hub itself always light and fast.

The full optimization dashboard (semaphore, actions, DeepSeek assistant, power
profile) lives in :class:`OptimizationWindow` in this same module.
"""
from __future__ import annotations

import threading

from .gfx import Gtk, Adw, HAS_ADW, add_app_menu

from core.logging_setup import get_logger
from core.optimizer import Optimizer
from core.paths import APP_DISPLAY_NAME, APP_SUBTITLE
from core.privilege import PrivilegeError
from core.system_state import SystemState

from deepseek_client import DeepSeekClient

log = get_logger("ui.main_window")


def _rounded_rect(cr, x, y, w, h, r):
    """Draw a rounded rectangle path (Cairo has no rounded_rectangle)."""
    r = min(r, w / 2, h / 2)
    cr.new_sub_path()
    cr.arc(x + w - r, y + r, r, -3.14159 / 2, 0)
    cr.arc(x + w - r, y + h - r, r, 0, 3.14159 / 2)
    cr.arc(x + r, y + h - r, r, 3.14159 / 2, 3.14159)
    cr.arc(x + r, y + r, r, 3.14159, 3 * 3.14159 / 2)
    cr.close_path()


class MainWindow(Adw.ApplicationWindow):  # type: ignore[name-defined]
    """Hub window: navigation + status light."""

    def __init__(self, app, **kwargs):
        super().__init__(application=app, **kwargs)
        self.set_default_size(520, 480)
        self.set_title(f"{APP_DISPLAY_NAME} — {APP_SUBTITLE}")

        self.state = SystemState()

        self._build_ui()
        self.refresh_status()

    # -- UI ----------------------------------------------------------------

    def _build_ui(self):
        header = Adw.HeaderBar()
        header.set_title_widget(Gtk.Label(label=f"{APP_DISPLAY_NAME} — {APP_SUBTITLE}"))
        add_app_menu(header)

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=16)
        content.set_margin_top(28)
        content.set_margin_bottom(28)
        content.set_margin_start(28)
        content.set_margin_end(28)

        if HAS_ADW:
            toolbar = Adw.ToolbarView()
            toolbar.add_top_bar(header)
            toolbar.set_content(content)
            self.set_content(toolbar)
        else:
            content.append(header)
            self.set_child(content)

        # Status light (with tooltip describing the state).
        self.status_light = Gtk.DrawingArea()
        self.status_light.set_size_request(72, 72)
        self.status_light.set_halign(Gtk.Align.CENTER)
        self.status_light.set_draw_func(self._draw_status_light)
        self._install_tooltip()
        content.append(self.status_light)

        self.status_caption = Gtk.Label(label="Comprobando estado…")
        self.status_caption.set_halign(Gtk.Align.CENTER)
        self.status_caption.set_wrap(True)
        content.append(self.status_caption)

        # Four large navigation buttons.
        nav_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        nav_box.set_valign(Gtk.Align.CENTER)
        nav_box.set_vexpand(True)

        self._add_nav_button(nav_box, "⚙ Optimización", self._open_optimization)
        self._add_nav_button(nav_box, "📦 Software", self._open_packages)
        self._add_nav_button(nav_box, "🔊 PipeWire", self._open_pipewire_config)
        self._add_nav_button(nav_box, "🔀 Enrutador", self._open_router)

        content.append(nav_box)

    def _add_nav_button(self, box, label, callback):
        btn = Gtk.Button(label=label)
        btn.set_size_request(-1, 56)
        btn.connect("clicked", lambda _b, cb=callback: cb())
        box.append(btn)

    # -- status light ------------------------------------------------------

    def _draw_status_light(self, area, cr, w, h):
        status = getattr(self, "_status", "red")
        colors = {
            "green": (0.20, 0.70, 0.40),
            "yellow": (0.95, 0.76, 0.20),
            "red": (0.90, 0.28, 0.28),
        }
        r, g, b = colors.get(status, colors["red"])
        cr.set_source_rgb(r, g, b)
        cr.arc(w / 2, h / 2, min(w, h) / 2 - 6, 0, 2 * 3.14159)
        cr.fill()
        # Soft glow.
        cr.set_source_rgba(r, g, b, 0.25)
        cr.arc(w / 2, h / 2, min(w, h) / 2, 0, 2 * 3.14159)
        cr.fill()

    def _install_tooltip(self):
        self.status_light.set_tooltip_text("Evaluando el estado del sistema…")

    def _status_message(self) -> str:
        summary = getattr(self, "_last_summary", None)
        if summary is None:
            return "Estado del sistema no disponible."
        status = summary.get("status", "red")
        if status == "green":
            return "El sistema está ÓPTIMO para producción musical en tiempo real."
        if status == "yellow":
            return ("El sistema funciona correctamente, pero faltan ajustes "
                    "recomendados (perfil de energía, kernel RT, etc.).")
        problems = summary.get("critical_problems", [])
        if problems:
            return "El sistema NO está optimizado: " + "; ".join(problems[:3])
        return "El sistema NO está optimizado para producción musical."

    # -- refresh -----------------------------------------------------------

    def refresh_status(self):
        def worker():
            return self.state.summarize()

        def done(summary):
            self._last_summary = summary
            self._status = summary.get("status", "red")
            self.status_light.queue_draw()
            self.status_light.set_tooltip_text(self._status_message())
            if self._status == "green":
                self.status_caption.set_text("🟢 Sistema óptimo para producción musical.")
            elif self._status == "yellow":
                self.status_caption.set_text("🟡 Optimizado, con ajustes recomendados pendientes.")
            else:
                self.status_caption.set_text("🔴 El sistema requiere optimización.")
            return False

        # The state gather may run quick subprocesses; do it off the UI thread.
        threading.Thread(target=self._run_worker, args=(worker, done), daemon=True).start()

    @staticmethod
    def _run_worker(fn, done):
        from gi.repository import GLib

        result = fn()
        GLib.idle_add(lambda: (done(result), False)[1])

    # -- navigation --------------------------------------------------------

    def _open_optimization(self):
        win = OptimizationWindow(self)
        win.present()

    def _open_packages(self):
        from .packages_window import PackagesWindow

        win = PackagesWindow(self)
        win.present()

    def _open_pipewire_config(self):
        from .pipewire_config_window import PipeWireConfigWindow

        win = PipeWireConfigWindow(self)
        win.present()

    def _open_router(self):
        from .router_window import RouterWindow

        win = RouterWindow(self)
        win.present()


class OptimizationWindow(Adw.ApplicationWindow):  # type: ignore[name-defined]
    """Optimization dashboard (semaphore + actions + DeepSeek + power profile)."""

    def __init__(self, hub: MainWindow):
        app = hub.get_application()
        super().__init__(application=app, transient_for=hub)
        self.set_default_size(720, 600)
        self.set_title("Optimización del sistema")

        self.state = hub.state
        self.optimizer = Optimizer()
        self.deepseek = DeepSeekClient()

        self._optimizing = False
        self._diagnosing = False

        self._build_ui()
        self.refresh_status()

    # -- UI ----------------------------------------------------------------

    def _build_ui(self):
        header = Adw.HeaderBar()
        add_app_menu(header)
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        content.set_margin_top(18)
        content.set_margin_bottom(18)
        content.set_margin_start(18)
        content.set_margin_end(18)

        if HAS_ADW:
            toolbar = Adw.ToolbarView()
            toolbar.add_top_bar(header)
            toolbar.set_content(content)
            self.set_content(toolbar)
        else:
            content.append(header)
            self.set_child(content)

        # Semaphore (compact).
        self.semaphore = Gtk.DrawingArea()
        self.semaphore.set_size_request(110, 210)
        self.semaphore.set_halign(Gtk.Align.CENTER)
        self.semaphore.set_draw_func(self._draw_semaphore)
        content.append(self.semaphore)

        self.summary_label = Gtk.Label(label="Comprobando estado…")
        self.summary_label.set_wrap(True)
        self.summary_label.set_justify(Gtk.Justification.CENTER)
        content.append(self.summary_label)

        self.problems_list = Gtk.ListBox()
        self.problems_list.set_selection_mode(Gtk.SelectionMode.NONE)
        self.problems_scroll = Gtk.ScrolledWindow()
        self.problems_scroll.set_vexpand(True)
        self.problems_scroll.set_propagate_natural_height(True)
        self.problems_scroll.set_child(self.problems_list)
        content.append(self.problems_scroll)

        actions = Gtk.Box(spacing=8)
        actions.set_halign(Gtk.Align.CENTER)

        self.optimize_btn = Gtk.Button(label="Optimizar sistema")
        self.optimize_btn.connect("clicked", self._on_optimize)
        self.optimize_btn.add_css_class("suggested-action")
        actions.append(self.optimize_btn)

        self.diagnose_btn = Gtk.Button(label="Diagnóstico asistido (DeepSeek)")
        self.diagnose_btn.connect("clicked", self._on_diagnose)
        actions.append(self.diagnose_btn)

        self.revert_btn = Gtk.Button(label="Revertir cambios")
        self.revert_btn.connect("clicked", self._on_revert)
        actions.append(self.revert_btn)

        content.append(actions)

        self._build_power_profile_section(content)

        self.answer_label = Gtk.Label(label="")
        self.answer_label.set_wrap(True)
        self.answer_label.set_justify(Gtk.Justification.LEFT)
        self.answer_label.set_margin_top(8)
        answer_scroll = Gtk.ScrolledWindow()
        answer_scroll.set_min_content_height(80)
        answer_scroll.set_child(self.answer_label)
        content.append(answer_scroll)

    # -- power profile -----------------------------------------------------

    def _build_power_profile_section(self, content):
        from core import power_profile as pp

        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=6)
        box.set_margin_top(8)

        title = Gtk.Label(label="⚡ Perfil de energía (opcional)")
        title.set_xalign(0)
        box.append(title)

        hint = Gtk.Label(
            label="Cambia a 'Rendimiento' solo cuando un proyecto sea muy "
                  "demandante. 'Ahorro' consume menos y genera menos calor."
        )
        hint.set_wrap(True)
        hint.set_xalign(0)
        box.append(hint)

        row = Gtk.Box(spacing=8)

        profiles = pp.available_profiles()
        if not profiles:
            profiles = [p for p, _ in pp.PROFILES]
        labels = [dict(pp.PROFILES).get(p, p) for p in profiles]

        self.power_combo = Gtk.DropDown.new_from_strings(labels)
        self._power_profile_ids = profiles

        cur = pp.current_profile()
        if cur.ok and cur.profile in profiles:
            self.power_combo.set_selected(profiles.index(cur.profile))

        self.power_combo.connect("notify::selected", self._on_power_profile_changed)
        row.append(self.power_combo)

        self.power_status = Gtk.Label(label="")
        self.power_status.set_xalign(0)
        self.power_status.set_wrap(True)
        row.append(self.power_status)

        box.append(row)
        content.append(box)

        if cur.ok:
            self.power_status.set_text(f"Actual: {cur.profile}")

    def _on_power_profile_changed(self, combo, _pspec):
        from core import power_profile as pp

        idx = combo.get_selected()
        if idx < 0 or idx >= len(self._power_profile_ids):
            return
        profile_id = self._power_profile_ids[idx]
        self.power_status.set_text(f"Cambiando a {profile_id}…")

        def worker():
            return pp.set_profile(profile_id)

        def done(result):
            if result.ok:
                self.power_status.set_text(f"✓ {result.message}")
            else:
                self.power_status.set_text(f"✗ {result.message}")

        threading.Thread(target=self._run_worker, args=(worker, done), daemon=True).start()

    # -- semaphore ---------------------------------------------------------

    def _draw_semaphore(self, area, cr, w, h):
        status = getattr(self, "_status", "red")
        colors = {
            "green": (0.20, 0.70, 0.40),
            "yellow": (0.95, 0.76, 0.20),
            "red": (0.90, 0.28, 0.28),
        }
        dim = (0.18, 0.18, 0.20)

        body_w = min(w - 8, 80)
        body_h = min(h - 8, 200)
        body_x = w / 2 - body_w / 2
        body_y = h / 2 - body_h / 2
        corner = body_w / 2
        light_radius = body_w / 2 - 10

        cr.set_source_rgba(0.06, 0.06, 0.09, 0.95)
        _rounded_rect(cr, body_x, body_y, body_w, body_h, corner)
        cr.fill()

        cx = w / 2
        step = body_h / 3
        positions = {
            "red": body_y + step / 2,
            "yellow": body_y + step * 1.5,
            "green": body_y + step * 2.5,
        }
        for name, (r, g, b) in colors.items():
            cy = positions[name]
            if status == name:
                cr.set_source_rgba(r, g, b, 0.25)
                cr.arc(cx, cy, light_radius + 8, 0, 2 * 3.14159)
                cr.fill()
                cr.set_source_rgb(r, g, b)
            else:
                cr.set_source_rgb(*dim)
            cr.arc(cx, cy, light_radius, 0, 2 * 3.14159)
            cr.fill()

    # -- refresh -----------------------------------------------------------

    def refresh_status(self):
        def worker():
            return self.state.summarize()

        def done(summary):
            self._last_summary = summary
            self._status = summary.get("status", "red")

            if self._status == "green":
                self.summary_label.set_text("🟢 Sistema óptimo para producción musical en tiempo real.")
            elif self._status == "yellow":
                self.summary_label.set_text(
                    "🟡 Sistema optimizado, pero faltan ajustes recomendados para un "
                    "rendimiento óptimo (ver lista)."
                )
            else:
                self.summary_label.set_text(
                    "🔴 El sistema no está optimizado. Se detectaron los siguientes problemas:"
                )

            child = self.problems_list.get_first_child()
            while child:
                nxt = child.get_next_sibling()
                self.problems_list.remove(child)
                child = nxt

            for check in summary["checks"]:
                if check["ok"]:
                    continue
                row = Gtk.ListBoxRow()
                hbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
                lbl = Gtk.Label(label=f"• {check['message']}")
                lbl.set_xalign(0)
                lbl.set_wrap(True)
                lbl.set_hexpand(True)
                hbox.append(lbl)
                if not check["critical"]:
                    dismiss = Gtk.Button(label="Descartar")
                    dismiss.set_valign(Gtk.Align.CENTER)
                    dismiss.connect("clicked", self._on_dismiss_check, check["id"])
                    hbox.append(dismiss)
                row.set_child(hbox)
                self.problems_list.append(row)

            self.semaphore.queue_draw()
            return False

        threading.Thread(target=self._run_worker, args=(worker, done), daemon=True).start()

    def _on_dismiss_check(self, _btn, check_id):
        self.state.dismiss_check(check_id)
        self.refresh_status()

    # -- actions -----------------------------------------------------------

    def _on_optimize(self, _btn):
        if self._optimizing:
            return
        self._optimizing = True
        self.optimize_btn.set_sensitive(False)
        self.summary_label.set_text("Aplicando optimizaciones (se pedirá contraseña)…")

        def worker():
            try:
                result = self.optimizer.optimize(install_kernel=False)
                parts = ["✅ Optimización aplicada correctamente."]
                if result.get("requires_reboot"):
                    parts.append("\n🔁 REINICIE el sistema para aplicar los cambios del kernel.")
                if result.get("requires_relogin"):
                    parts.append("\n🔐 Cierre y vuelva a abrir sesión para aplicar los cambios de grupo.")
                message = "".join(parts)
                log.info("Optimización completada: %s", message)
                return (True, message)
            except PrivilegeError as exc:
                log.warning("Error de privilegios en optimización: %s", exc)
                return (False, f"Error de privilegios: {exc}")
            except Exception as exc:  # noqa: BLE001
                log.exception("Optimización falló")
                return (False, f"Error inesperado: {exc}")

        threading.Thread(target=self._run_worker, args=(worker, self._after_optimize), daemon=True).start()

    def _after_optimize(self, result):
        ok, message = result
        self.answer_label.set_text(message)
        self._optimizing = False
        self.optimize_btn.set_sensitive(True)
        self.refresh_status()

    def _on_revert(self, _btn):
        self.revert_btn.set_sensitive(False)
        self.summary_label.set_text("Revirtiendo cambios (se pedirá contraseña)…")

        def worker():
            try:
                undone = self.optimizer.revert()
                return (True, "Cambios revertidos:\n" + "\n".join(undone))
            except Exception as exc:  # noqa: BLE001
                return (False, f"No se pudo revertir: {exc}")

        def done(result):
            ok, message = result
            self.summary_label.set_text(message)
            self.revert_btn.set_sensitive(True)
            self.refresh_status()

        threading.Thread(target=self._run_worker, args=(worker, done), daemon=True).start()

    def _on_diagnose(self, _btn):
        if self._diagnosing:
            return
        if not DeepSeekClient.is_configured():
            self.answer_label.set_text(
                "Configure primero su clave API de DeepSeek (menú Preferencias o variable DEEPSEEK_API_KEY)."
            )
            return
        self._diagnosing = True
        self.diagnose_btn.set_sensitive(False)
        self.answer_label.set_text("Consultando a DeepSeek…")

        def worker():
            try:
                text = self.deepseek.diagnose_sync(self._last_summary)
                return (True, text)
            except Exception as exc:  # noqa: BLE001
                return (False, f"Error al consultar DeepSeek: {exc}")

        threading.Thread(
            target=self._run_worker, args=(worker, self._after_diagnose), daemon=True
        ).start()

    def _after_diagnose(self, result):
        ok, text = result
        prefix = "" if ok else "⚠️ "
        self.answer_label.set_text(prefix + text)
        self._diagnosing = False
        self.diagnose_btn.set_sensitive(True)

    @staticmethod
    def _run_worker(fn, done):
        from gi.repository import GLib

        result = fn()
        GLib.idle_add(lambda: (done(result), False)[1])
