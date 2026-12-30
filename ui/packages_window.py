"""Software manager window: bloatware removal + curated audio catalog install."""
from __future__ import annotations

import threading

from .gfx import Gtk, Adw, HAS_ADW, add_app_menu
from core.package_manager import (
    PackageManager, AUDIO_CATALOG, BLOATWARE_LEVELS, BLOATWARE_LEVEL_LABELS,
)


class PackagesWindow(Adw.ApplicationWindow):  # type: ignore[name-defined]
    def __init__(self, parent):
        super().__init__(application=parent.get_application(), transient_for=parent)
        self.set_default_size(760, 600)
        self.set_title("Gestor de Software")

        self.pm = PackageManager()

        # Re-entrancy guards: apt operations must never run concurrently, or
        # dpkg raises a frontend lock error.  Track in-flight operations here.
        self._apt_busy = False

        content = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=12)
        content.set_margin_top(18)
        content.set_margin_bottom(18)
        content.set_margin_start(18)
        content.set_margin_end(18)

        if HAS_ADW:
            toolbar = Adw.ToolbarView()
            hb = Adw.HeaderBar()
            add_app_menu(hb)
            toolbar.add_top_bar(hb)
            toolbar.set_content(content)
            self.set_content(toolbar)
        else:
            self.set_child(content)

        # Notebook with two tabs: removal and catalog.
        notebook = Gtk.Notebook()
        notebook.set_vexpand(True)
        content.append(notebook)

        notebook.append_page(self._build_removal_tab(), Gtk.Label(label="Eliminar bloatware"))
        notebook.append_page(self._build_catalog_tab(), Gtk.Label(label="Instalar software de audio"))

    # -- removal tab -------------------------------------------------------

    def _build_removal_tab(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(12)
        box.set_margin_start(12)
        box.set_margin_end(12)
        box.set_margin_bottom(12)

        hint = Gtk.Label(
            label="Filtra por nivel de riesgo. Los paquetes marcados como "
                  "'Seguro' (juegos, ofimática) se eliminan sin riesgo. Los "
                  "de 'Precaución' o 'Riesgo' pueden arrastrar dependencias "
                  "del escritorio. Se pedirá confirmación y contraseña."
        )
        hint.set_wrap(True)
        hint.set_xalign(0)
        box.append(hint)

        # Bloatware-risk filter row.
        filter_row = Gtk.Box(orientation=Gtk.Orientation.HORIZONTAL, spacing=8)
        filter_lbl = Gtk.Label(label="Nivel de bloatware:")
        filter_lbl.set_xalign(0)
        filter_row.append(filter_lbl)

        # Options: Todos, bajo (1), medio (2), alto (3).
        filter_opts = [
            "Todos los niveles",
            "Riesgo bajo (seguro de eliminar)",
            "Riesgo medio (precaución)",
            "Riesgo alto (puede romper el escritorio)",
        ]
        self.filter_combo = Gtk.DropDown.new_from_strings(filter_opts)
        self.filter_combo.set_selected(0)
        self.filter_combo.connect("notify::selected", self._on_filter_changed)
        filter_row.append(self.filter_combo)
        box.append(filter_row)

        search = Gtk.SearchEntry()
        search.set_placeholder_text("Filtrar paquetes instalados…")
        box.append(search)

        scroll = Gtk.ScrolledWindow()
        scroll.set_vexpand(True)
        self.pkg_listbox = Gtk.ListBox()
        self.pkg_listbox.set_selection_mode(Gtk.SelectionMode.NONE)
        scroll.set_child(self.pkg_listbox)
        box.append(scroll)

        # Checkbox per package; classified packages are pre-highlighted.
        self._package_checkboxes = {}
        self._current_filter = None  # None = all levels

        status = Gtk.Label(label="Cargando lista de paquetes…")
        box.append(status)
        self._removal_status = status

        remove_btn = Gtk.Button(label="Eliminar seleccionados (purge)")
        remove_btn.add_css_class("destructive-action")
        remove_btn.connect("clicked", self._on_remove)
        box.append(remove_btn)

        # Load packages in background.
        search.connect("search-changed", self._on_search)
        self._all_packages = []
        threading.Thread(target=self._load_packages, daemon=True).start()
        return box

    def _load_packages(self):
        self._all_packages = self.pm.list_installed()
        from gi.repository import GLib
        GLib.idle_add(self._populate_packages, self._all_packages)

    def _populate_packages(self, packages):
        # Prefer classified (bloatware) packages first, then the rest.
        def sort_key(pkg):
            level = BLOATWARE_LEVELS.get(pkg.name, 0)
            return (0 if level > 0 else 1, pkg.name.lower())

        for pkg in sorted(packages, key=sort_key):
            row = Gtk.ListBoxRow()
            level = BLOATWARE_LEVELS.get(pkg.name, 0)
            label = f"{pkg.name}  ({pkg.version})"
            if level > 0:
                tag = BLOATWARE_LEVEL_LABELS.get(level, "")
                label = f"{pkg.name}  ({pkg.version})  —  {tag}"
            check = Gtk.CheckButton(label=label)
            check.set_active(level == 1)  # pre-check the "safe" ones
            check.connect("toggled", self._on_pkg_toggle, pkg.name)
            row.set_child(check)
            row._risk_level = level
            self.pkg_listbox.append(row)
            self._package_checkboxes[pkg.name] = check
        self._removal_status.set_text(f"{len(packages)} paquetes instalados.")
        self._apply_visibility()
        return False

    def _on_pkg_toggle(self, check, name):
        pass  # state tracked via check.get_active() at removal time

    def _on_filter_changed(self, combo, _pspec):
        idx = combo.get_selected()
        # idx 0 = todos, 1 = seguro(1), 2 = precaución(2), 3 = riesgo(3)
        self._current_filter = None if idx == 0 else idx
        self._apply_visibility()

    def _apply_visibility(self):
        """Show/hide rows based on the selected bloatware-risk filter."""
        lvl = self._current_filter
        child = self.pkg_listbox.get_first_child()
        while child:
            risk = getattr(child, "_risk_level", 0)
            # For filters 2/3 we show classified bloatware; 'todos' shows all.
            if lvl is None:
                visible = True
            else:
                visible = risk == lvl
            child.set_visible(visible)
            child = child.get_next_sibling()

    def _on_search(self, entry):
        text = entry.get_text().lower()
        child = self.pkg_listbox.get_first_child()
        while child:
            check = child.get_child()
            name = check.get_label().split("  ")[0].lower()
            risk = getattr(child, "_risk_level", 0)
            lvl = self._current_filter
            visible_by_filter = (lvl is None) or (risk == lvl)
            child.set_visible(visible_by_filter and (text in name))
            child = child.get_next_sibling()

    def _selected_for_removal(self):
        return [name for name, check in self._package_checkboxes.items() if check.get_active()]

    def _on_remove(self, _btn):
        if self._apt_busy:
            self._removal_status.set_text("Ya hay una operación de paquetes en curso…")
            return
        selected = self._selected_for_removal()
        if not selected:
            self._removal_status.set_text("No hay paquetes seleccionados.")
            return
        # Explicit confirmation dialog.
        def confirm():
            self._apt_busy = True
            self._removal_status.set_text("Eliminando… (se pedirá contraseña)")
            threading.Thread(target=self._do_remove, args=(selected,), daemon=True).start()

        # GTK4 MessageDialog (note: no format_secondary_text in GTK4; add a
        # secondary label to the content area instead).
        dlg = Gtk.MessageDialog(
            transient_for=self,
            modal=True,
            message_type=Gtk.MessageType.WARNING,
            buttons=Gtk.ButtonsType.OK_CANCEL,
            text="¿Eliminar paquetes?",
        )
        secondary = Gtk.Label(
            label="Se ejecutará: apt-get remove --purge sobre:\n"
                  + "\n".join(selected)
                  + "\n\nEsto puede desinstalar dependencias. ¿Continuar?"
        )
        secondary.set_wrap(True)
        secondary.set_xalign(0)
        # GTK4: append to the dialog content area (message_area is deprecated).
        content_box = dlg.get_content_area() if hasattr(dlg, "get_content_area") else dlg.get_message_area()
        content_box.append(secondary)

        def on_response(_d, resp):
            if resp in (Gtk.ResponseType.OK, Gtk.ResponseType.YES):
                confirm()
            dlg.destroy()

        dlg.connect("response", on_response)
        dlg.show()

    def _do_remove(self, selected):
        try:
            result = self.pm.remove_packages(selected, purge=True)
            message = f"✓ Eliminados: {', '.join(result['removed'])}"
        except Exception as exc:  # noqa: BLE001
            message = f"✗ Error: {exc}"
        from gi.repository import GLib
        GLib.idle_add(self._finish_apt_op, message, self._removal_status)

    # -- catalog tab -------------------------------------------------------

    def _build_catalog_tab(self):
        box = Gtk.Box(orientation=Gtk.Orientation.VERTICAL, spacing=8)
        box.set_margin_top(12)
        box.set_margin_start(12)
        box.set_margin_end(12)
        box.set_margin_bottom(12)

        label = Gtk.Label(label="Catálogo curado de software de audio para Debian.")
        label.set_xalign(0)
        box.append(label)

        scroll = Gtk.ScrolledWindow()
        scroll.set_vexpand(True)
        listbox = Gtk.ListBox()
        scroll.set_child(listbox)
        box.append(scroll)

        self._catalog_checkboxes = {}
        installed = self.pm.installed_names()
        for category, pkgs in AUDIO_CATALOG.items():
            cat_row = Gtk.ListBoxRow()
            cat_lbl = Gtk.Label(label=f"—— {category} ——")
            cat_lbl.set_xalign(0)
            cat_row.set_child(cat_lbl)
            cat_row.set_selectable(False)
            cat_row.set_activatable(False)
            listbox.append(cat_row)

            for pkg in pkgs:
                row = Gtk.ListBoxRow()
                check = Gtk.CheckButton(label=f"{pkg['name']} — {pkg['desc']}")
                already = pkg["name"] in installed
                check.set_sensitive(not already)
                if already:
                    check.set_label(f"{pkg['name']} — {pkg['desc']}  [instalado]")
                check.connect("toggled", self._on_catalog_toggle, pkg["name"])
                row.set_child(check)
                listbox.append(row)
                self._catalog_checkboxes[pkg["name"]] = check

        self._catalog_status = Gtk.Label(label="")
        box.append(self._catalog_status)

        install_btn = Gtk.Button(label="Instalar seleccionados")
        install_btn.add_css_class("suggested-action")
        install_btn.connect("clicked", self._on_install)
        box.append(install_btn)
        return box

    def _on_catalog_toggle(self, check, name):
        pass

    def _on_install(self, _btn):
        if self._apt_busy:
            self._catalog_status.set_text("Ya hay una operación de paquetes en curso…")
            return
        selected = [n for n, c in self._catalog_checkboxes.items() if c.get_active()]
        if not selected:
            self._catalog_status.set_text("No hay paquetes seleccionados.")
            return
        self._apt_busy = True
        self._catalog_status.set_text("Instalando… (se pedirá contraseña)")
        threading.Thread(target=self._do_install, args=(selected,), daemon=True).start()

    def _do_install(self, selected):
        try:
            result = self.pm.install_packages(selected)
            message = f"✓ Instalados: {', '.join(result['installed'])}"
        except Exception as exc:  # noqa: BLE001
            message = f"✗ Error: {exc}"
        from gi.repository import GLib
        GLib.idle_add(self._finish_apt_op, message, self._catalog_status)

    def _finish_apt_op(self, message, status_label):
        self._apt_busy = False
        status_label.set_text(message)
        return False
