"""PipeWire router window: a Patchance-style two-pane patchbay.

Inspired by Patchance's clean, list-based UI (rather than a heavy canvas), we
present two scrollable columns:

  * Left  — output ports, grouped by node (category headers collapsed visually).
  * Right — input ports, grouped by node.

The interaction model is simple and robust:

  1. Click an output port in the left list to select it.
  2. Click an input port in the right list to create the connection.
  3. Existing links are shown in a separate list below, with a button to
     disconnect each one.

This avoids fragile drag-and-drop / custom canvas hit-testing entirely, stays
extremely light, and remains fully functional on any GTK4 setup.
"""
from __future__ import annotations

import threading
from typing import List, Optional, Tuple

from .gfx import Gtk, Adw, HAS_ADW, add_app_menu
from core.router import PipeWireRouter, Node, Port

from deepseek_client import DeepSeekClient


class RouterWindow(Adw.ApplicationWindow):  # type: ignore[name-defined]
    def __init__(self, parent):
        super().__init__(application=parent.get_application(), transient_for=parent)
        self.set_default_size(1000, 680)
        self.set_title("Enrutador de PipeWire")

        self.router = PipeWireRouter()
        self.deepseek = DeepSeekClient()

        self._nodes: List[Node] = []
        self._links: List[Tuple[str, str]] = []
        self._selected_out: Optional[Port] = None

        self._build_ui()
        self._on_refresh(None)
        self._refresh_scenes()

    # -- UI ----------------------------------------------------------------

    def _build_ui(self):
        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        content.set_margin_bottom(8)

        if HAS_ADW:
            toolbar = Adw.ToolbarView()
            hb = Adw.HeaderBar()
            add_app_menu(hb)
            toolbar.add_top_bar(hb)
            toolbar.set_content(content)
            self.set_content(toolbar)
        else:
            self.set_child(content)

        # Toolbar row.
        tools = Gtk.Box(spacing=8)
        tools.set_margin_top(8)
        tools.set_margin_start(8)
        tools.set_margin_end(8)

        refresh = Gtk.Button(label="Actualizar")
        refresh.connect("clicked", self._on_refresh)
        tools.append(refresh)

        self.scene_combo = Gtk.DropDown.new_from_strings(["— escenas —"])
        tools.append(self.scene_combo)

        save_btn = Gtk.Button(label="Guardar escena")
        save_btn.connect("clicked", self._on_save_scene)
        tools.append(save_btn)

        load_btn = Gtk.Button(label="Cargar escena")
        load_btn.connect("clicked", self._on_load_scene)
        tools.append(load_btn)

        content.append(tools)

        # Step-by-step instructions (makes the workflow obvious).
        instr = Gtk.Label(
            label="1) Selecciona una SALIDA (izquierda, lo que emite)  →  "
                  "2) Selecciona una ENTRADA (derecha, lo que recibe)  →  "
                  "3) Pulsa «Conectar seleccionados»."
        )
        instr.set_wrap(True)
        instr.set_xalign(0)
        instr.set_margin_start(8)
        instr.set_margin_end(8)
        content.append(instr)

        # Search/filter box for ports.
        self.search_entry = Gtk.SearchEntry()
        self.search_entry.set_placeholder_text("Filtrar por nombre de nodo o puerto…")
        self.search_entry.set_margin_start(8)
        self.search_entry.set_margin_end(8)
        self.search_entry.connect("search-changed", self._on_search_changed)
        content.append(self.search_entry)

        # Two-pane patchbay.
        panes = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        panes.set_hexpand(True)
        panes.set_vexpand(True)
        panes.set_margin_start(8)
        panes.set_margin_end(8)

        # Left: outputs.
        out_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        out_box.set_hexpand(True)
        out_lbl = Gtk.Label(label="SALIDAS — lo que emite (selecciona una)")
        out_lbl.add_css_class("heading")
        out_lbl.set_halign(Gtk.Align.START)
        out_box.append(out_lbl)
        self.out_list = Gtk.ListBox()
        self.out_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.out_list.connect("row-selected", self._on_out_selected)
        out_scroll = Gtk.ScrolledWindow()
        out_scroll.set_hexpand(True)
        out_scroll.set_vexpand(True)
        out_scroll.set_child(self.out_list)
        out_box.append(out_scroll)
        panes.append(out_box)

        # Right: inputs.
        in_box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=4)
        in_box.set_hexpand(True)
        in_lbl = Gtk.Label(label="ENTRADAS — lo que recibe (selecciona una)")
        in_lbl.add_css_class("heading")
        in_lbl.set_halign(Gtk.Align.START)
        in_box.append(in_lbl)
        self.in_list = Gtk.ListBox()
        self.in_list.set_selection_mode(Gtk.SelectionMode.SINGLE)
        self.in_list.connect("row-activated", self._on_in_activated)
        self.in_list.connect("row-selected", self._on_in_selected)
        in_scroll = Gtk.ScrolledWindow()
        in_scroll.set_hexpand(True)
        in_scroll.set_vexpand(True)
        in_scroll.set_child(self.in_list)
        in_box.append(in_scroll)
        panes.append(in_box)

        content.append(panes)

        # Action row.
        action_row = Gtk.Box(spacing=8)
        action_row.set_margin_start(8)
        action_row.set_margin_end(8)

        self.connect_btn = Gtk.Button(label="Conectar seleccionados")
        self.connect_btn.add_css_class("suggested-action")
        self.connect_btn.connect("clicked", self._on_connect_clicked)
        self.connect_btn.set_sensitive(False)
        action_row.append(self.connect_btn)

        self.status_label = Gtk.Label(label="Selecciona una salida y una entrada.")
        self.status_label.set_xalign(0)
        self.status_label.set_hexpand(True)
        action_row.append(self.status_label)

        content.append(action_row)

        # Existing links list.
        links_lbl = Gtk.Label(label="Conexiones actuales")
        links_lbl.add_css_class("heading")
        links_lbl.set_halign(Gtk.Align.START)
        links_lbl.set_margin_start(8)
        links_lbl.set_margin_top(4)
        content.append(links_lbl)

        self.links_list = Gtk.ListBox()
        self.links_list.set_selection_mode(Gtk.SelectionMode.NONE)
        links_scroll = Gtk.ScrolledWindow()
        links_scroll.set_min_content_height(120)
        links_scroll.set_margin_start(8)
        links_scroll.set_margin_end(8)
        links_scroll.set_child(self.links_list)
        content.append(links_scroll)

        # DeepSeek assistant bar.
        ai_bar = Gtk.Box(spacing=6)
        ai_bar.set_margin_start(8)
        ai_bar.set_margin_end(8)
        ai_bar.set_margin_top(4)
        self.ai_entry = Gtk.Entry()
        self.ai_entry.set_placeholder_text("Describe un flujo de señal (DeepSeek)…")
        self.ai_entry.set_hexpand(True)
        ai_bar.append(self.ai_entry)
        ai_btn = Gtk.Button(label="Sugerir ruteo")
        ai_btn.connect("clicked", self._on_suggest)
        ai_bar.append(ai_btn)
        content.append(ai_bar)

        self.ai_result = Gtk.Label(label="")
        self.ai_result.set_wrap(True)
        self.ai_result.set_xalign(0)
        self.ai_result.set_margin_start(8)
        self.ai_result.set_margin_end(8)
        content.append(self.ai_result)

    # -- selection ---------------------------------------------------------

    def _on_out_selected(self, listbox, row):
        port = getattr(row, "port", None) if row is not None else None
        self._selected_out = port
        self._update_connect_sensitivity()

    def _on_in_selected(self, listbox, row):
        self._update_connect_sensitivity()

    def _on_in_activated(self, listbox, row):
        # Double-click / Enter on an input connects directly.
        port = getattr(row, "port", None) if row is not None else None
        if port is not None and self._selected_out is not None:
            self._connect(self._selected_out, port)

    def _update_connect_sensitivity(self):
        in_row = self.in_list.get_selected_row()
        in_port = getattr(in_row, "port", None) if in_row is not None else None
        self.connect_btn.set_sensitive(self._selected_out is not None and in_port is not None)

    def _on_connect_clicked(self, _btn):
        in_row = self.in_list.get_selected_row()
        in_port = getattr(in_row, "port", None) if in_row is not None else None
        if self._selected_out is None or in_port is None:
            return
        self._connect(self._selected_out, in_port)

    # -- refresh -----------------------------------------------------------

    def _on_refresh(self, _btn):
        threading.Thread(target=self._do_refresh, daemon=True).start()

    def _do_refresh(self):
        self._nodes = self.router.list_nodes()
        self._links = self.router.list_links()
        from gi.repository import GLib
        GLib.idle_add(self._after_refresh)

    def _after_refresh(self):
        self._populate_port_lists()
        self._populate_links()
        return False

    def _on_search_changed(self, _entry):
        self._populate_port_lists()

    def _populate_port_lists(self):
        # Clear lists.
        for lst in (self.out_list, self.in_list):
            child = lst.get_first_child()
            while child:
                nxt = child.get_next_sibling()
                lst.remove(child)
                child = nxt

        text = ""
        if hasattr(self, "search_entry"):
            text = self.search_entry.get_text().strip().lower()

        # Human-friendly description per node name (for clearer headers).
        desc = {n.name: (n.description if n.description and n.description != n.name else "")
                for n in self._nodes}

        outputs = [p for n in self._nodes for p in n.ports if p.direction == "out"]
        inputs = [p for n in self._nodes for p in n.ports if p.direction == "in"]

        def matches(p):
            if not text:
                return True
            hay = " ".join((p.node_name, p.port_name, desc.get(p.node_name, ""))).lower()
            return text in hay

        outputs = [p for p in outputs if matches(p)]
        inputs = [p for p in inputs if matches(p)]

        outputs.sort(key=lambda p: (p.category, p.node_name, p.port_name))
        inputs.sort(key=lambda p: (p.category, p.node_name, p.port_name))

        self._append_port_rows(self.out_list, outputs, desc)
        self._append_port_rows(self.in_list, inputs, desc)

    def _append_port_rows(self, listbox, ports, desc):
        # Group by (category, node) and add a header row for each group.
        if not ports:
            empty = Gtk.ListBoxRow()
            empty.set_selectable(False)
            empty.set_activatable(False)
            lbl = Gtk.Label(label="(sin resultados)")
            lbl.set_xalign(0)
            empty.set_child(lbl)
            listbox.append(empty)
            return

        last_key = None
        for p in ports:
            key = (p.category, p.node_name)
            if key != last_key:
                last_key = key
                # Category / node header (prefer the human description).
                cat_row = Gtk.ListBoxRow()
                cat_row.set_selectable(False)
                cat_row.set_activatable(False)
                title = desc.get(p.node_name) or p.node_name
                cat_lbl = Gtk.Label(label=f"[ {p.category} ]  {title}")
                cat_lbl.set_xalign(0)
                cat_lbl.set_wrap(True)
                cat_lbl.add_css_class("heading")
                cat_row.set_child(cat_lbl)
                cat_row.set_tooltip_text(p.node_name)
                listbox.append(cat_row)

            row = Gtk.ListBoxRow()
            row.port = p  # attach port for selection handler
            lbl = Gtk.Label(label=f"   {p.port_name}")
            lbl.set_xalign(0)
            row.set_child(lbl)
            row.set_tooltip_text(p.full_name)
            listbox.append(row)

    def _populate_links(self):
        child = self.links_list.get_first_child()
        while child:
            nxt = child.get_next_sibling()
            self.links_list.remove(child)
            child = nxt

        if not self._links:
            row = Gtk.ListBoxRow()
            row.set_selectable(False)
            row.set_activatable(False)
            lbl = Gtk.Label(label="(sin conexiones)")
            lbl.set_xalign(0)
            row.set_child(lbl)
            self.links_list.append(row)
            return

        for out, inp in self._links:
            row = Gtk.ListBoxRow()
            hbox = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
            lbl = Gtk.Label(label=f"{out}  →  {inp}")
            lbl.set_xalign(0)
            lbl.set_wrap(True)
            lbl.set_hexpand(True)
            hbox.append(lbl)
            btn = Gtk.Button(label="✕")
            btn.set_valign(Gtk.Align.CENTER)
            btn.connect("clicked", self._on_disconnect, out, inp)
            hbox.append(btn)
            row.set_child(hbox)
            self.links_list.append(row)

    # -- connect / disconnect ---------------------------------------------

    def _connect(self, out: Port, inp: Port):
        self.status_label.set_text(f"Conectando {out.port_name} → {inp.port_name}…")

        def worker():
            return self.router.connect(out.full_name, inp.full_name)

        def done(result):
            ok, msg = result
            if ok:
                self.status_label.set_text(f"✓ Conectado {out.port_name} → {inp.port_name}")
            else:
                self.status_label.set_text(f"✗ No se pudo conectar: {msg}")
            self._selected_out = None
            self._on_refresh(None)

        threading.Thread(target=self._run_bg, args=(worker, done), daemon=True).start()

    def _on_disconnect(self, _btn, out, inp):
        def worker():
            return self.router.disconnect(out, inp)

        def done(result):
            ok, msg = result
            self.status_label.set_text("✓ Desconectado." if ok else f"✗ No se pudo desconectar: {msg}")
            self._on_refresh(None)

        threading.Thread(target=self._run_bg, args=(worker, done), daemon=True).start()

    @staticmethod
    def _run_bg(fn, done):
        from gi.repository import GLib

        result = fn()
        GLib.idle_add(lambda: (done(result), False)[1])

    # -- scenes ------------------------------------------------------------

    def _refresh_scenes(self):
        scenes = self.router.list_scenes()
        model = Gtk.StringList.new(["— escenas —", *scenes])
        self.scene_combo.set_model(model)

    def _on_save_scene(self, _btn):
        dialog = Gtk.Dialog(transient_for=self, title="Nombre de la escena")
        dialog.add_button("Cancelar", Gtk.ResponseType.CANCEL)
        dialog.add_button("Guardar", Gtk.ResponseType.OK)
        entry = Gtk.Entry()
        dialog.get_content_area().append(entry)
        dialog.connect("response", self._save_scene_response, entry)
        dialog.show()

    def _save_scene_response(self, dialog, resp, entry):
        if resp == Gtk.ResponseType.OK and entry.get_text().strip():
            self.router.save_scene(entry.get_text().strip())
            self._refresh_scenes()
        dialog.destroy()

    def _on_load_scene(self, _btn):
        idx = self.scene_combo.get_selected()
        if idx <= 0:
            return
        name = self.scene_combo.get_model().get_string(idx)
        threading.Thread(target=self._do_load_scene, args=(name,), daemon=True).start()

    def _do_load_scene(self, name):
        try:
            result = self.router.apply_scene(name)
            message = f"Escena '{name}' aplicada: {result['applied']} conexiones."
            if result["failed"]:
                message += f" ({len(result['failed'])} fallos)"
        except Exception as exc:  # noqa: BLE001
            message = f"Error al aplicar escena: {exc}"
        from gi.repository import GLib
        GLib.idle_add(self.status_label.set_text, message)

    # -- deepseek assistant ------------------------------------------------

    def _on_suggest(self, _btn):
        request = self.ai_entry.get_text().strip()
        if not request:
            return
        if not DeepSeekClient.is_configured():
            self.ai_result.set_text("Configure su clave API de DeepSeek primero.")
            return
        nodes_payload = [
            {"name": n.name, "description": n.description, "category": n.category,
             "ports": [{"name": p.port_name, "direction": p.direction} for p in n.ports]}
            for n in self._nodes
        ]
        self.ai_result.set_text("Consultando a DeepSeek…")
        threading.Thread(target=self._do_suggest, args=(nodes_payload, request), daemon=True).start()

    def _do_suggest(self, nodes_payload, request):
        try:
            text = self.deepseek.suggest_routing_sync(nodes_payload, request)
        except Exception as exc:  # noqa: BLE001
            text = f"Error: {exc}"
        from gi.repository import GLib
        GLib.idle_add(self.ai_result.set_text, text)
