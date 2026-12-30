"""Package management: bloatware removal and curated audio software install.

Installed-package enumeration uses ``dpkg-query`` (a lightweight, fast
approach that does not need root).  Removal and installation run through
:func:`core.privilege.run_root` (pkexec) using ``apt-get``.

The curated audio catalog maps human-readable names to Debian package names,
and is grouped by category so the UI can present a clean, navigable list.
"""
from __future__ import annotations

import logging
import shutil
import subprocess
from dataclasses import dataclass
from typing import Dict, List

from .privilege import run_root

# Environment and options to make apt-get/dpkg fully NON-INTERACTIVE.
# Without these, running under pkexec (no TTY) makes apt hang forever on a
# debconf / conffile / needrestart prompt (the classic dpkg-lock hang).
APT_ENV = {
    "DEBIAN_FRONTEND": "noninteractive",
    "NEEDRESTART_SUSPEND": "1",
    "APT_LISTCHANGES_FRONTEND": "none",
    "UCF_FORCE_CONFFOLD": "1",
}
APT_CONFFILE_OPTS = [
    "-o", "Dpkg::Options::=--force-confdef",
    "-o", "Dpkg::Options::=--force-confold",
]

log = logging.getLogger("leonor.packages")


@dataclass
class Package:
    """A single installed or catalog package."""

    name: str
    version: str = ""
    description: str = ""
    installed: bool = False


# Curated catalog of audio packages VERIFIED to exist in Debian 13 (Trixie).
#
# Removed (broken/absent in Trixie): carla, patchage, pw-viz, multimedia-audio.
# Note: 'carla' was dropped from Debian 13 (Python/pyqt packaging conflict);
# 'patchage' is no longer packaged.  Use the app's own router (or qpwgraph/
# helvum) as the patchbay instead.
AUDIO_CATALOG: Dict[str, List[Dict[str, str]]] = {
    "Metapaquetes": [
        {"name": "multimedia-jack", "desc": "Meta-paquete JACK (audio de baja latencia)"},
        {"name": "pipewire-audio", "desc": "Audio a través de PipeWire"},
        {"name": "pipewire-jack", "desc": "Compatibilidad JACK vía PipeWire (libjack reemplazo)"},
    ],
    "DAW / Secuenciadores": [
        {"name": "ardour", "desc": "DAW profesional para grabación y mezcla"},
        {"name": "qtractor", "desc": "Secuenciador MIDI/audio multitrack ligero"},
        {"name": "lmms", "desc": "Estudio de producción musical (estilo FL Studio)"},
    ],
    "Plugins / Efectos": [
        {"name": "lsp-plugins", "desc": "Suite LSP de plugins (versión completa)"},
        {"name": "lsp-plugins-lv2", "desc": "Suite LSP en formato LV2"},
        {"name": "calf-plugins", "desc": "Suite Calf de efectos (reverb, EQ, compresor)"},
        {"name": "x42-plugins", "desc": "Colección x42 de plugins LV2"},
        {"name": "dragonfly-reverb", "desc": "Reverbs de sala/placa (LV2)"},
        {"name": "tap-plugins", "desc": "Plugins TAP (ecualizadores, dinámica)"},
        {"name": "zam-plugins", "desc": "Suite Zam (ZamComp, ZamEQ...)"},
        {"name": "guitarix", "desc": "Amplificador de guitarra virtual (standalone + LV2)"},
        {"name": "drumgizmo", "desc": "Batería multi-canal (plugin LV2)"},
        {"name": "zynaddsubfx-lv2", "desc": "Sintetizador ZynAddSubFX"},
    ],
    "Utilidades / Patchbay": [
        {"name": "qjackctl", "desc": "Panel de control JACK/PipeWire"},
        {"name": "qpwgraph", "desc": "Patchbay visual de PipeWire (alternativa a Qpwgraph)"},
        {"name": "helvum", "desc": "Patchbay de PipeWire minimalista (GTK)"},
        {"name": "raysession", "desc": "Gestor de sesiones de audio (NSM)"},
        {"name": "libspa-0.2-jack", "desc": "Soporte JACK en PipeWire (SPA plugin)"},
    ],
}

# ---------------------------------------------------------------------------
# Bloatware classification by SYSTEM-BREAK RISK when removed.
#
# The level reflects how likely removing the package is to break the desktop
# session or core functionality -- NOT merely how "optional" the app is.
#
#   0 = Esencial  — core system/dependencies (not listed; never offered).
#   1 = Bajo      — standalone app: removing it leaves the system fully usable
#                   (games, office, media, mail, messengers, standalone tools).
#   2 = Medio     — default desktop app / meta-package member: removing it may
#                   pull a desktop meta-package or reduce convenience, but the
#                   session keeps working (dolphin, konsole, kate, okular...).
#   3 = Alto      — core session/desktop component: removing it WILL break the
#                   desktop or essential functionality (plasma-*, kwin,
#                   systemsettings, plasma-pa, sddm, gnome-shell, pipewire...).
# ---------------------------------------------------------------------------
BLOATWARE_LEVELS: Dict[str, int] = {
    # === Nivel 1 (bajo riesgo) — apps independientes, seguro de eliminar ===
    # Juegos GNOME
    "gnome-games": 1, "aisleriot": 1, "gnome-mahjongg": 1, "gnome-mines": 1,
    "gnome-sudoku": 1, "quadrapassel": 1, "five-or-more": 1, "four-in-a-row": 1,
    "gnome-chess": 1, "gnome-robots": 1, "gnome-tetravex": 1, "iagno": 1,
    "lightsoff": 1, "swell-foop": 1, "tali": 1, "hitori": 1, "gnome-klotski": 1,
    "gnome-nibbles": 1, "gnome-2048": 1,
    # Ofimática
    "libreoffice-writer": 1, "libreoffice-calc": 1, "libreoffice-impress": 1,
    "libreoffice-base": 1, "libreoffice-draw": 1, "libreoffice-math": 1,
    "libreoffice-core": 1,
    # Multimedia / navegadores / mensajería / gráficos
    "rhythmbox": 1, "transmission-gtk": 1, "transmission-common": 1,
    "gnome-weather": 1, "gnome-maps": 1, "gnome-contacts": 1,
    "gnome-calendar": 1, "evolution": 1, "cheese": 1, "gnome-photos": 1,
    "thunderbird": 1, "firefox-esr": 1, "gimp": 1, "inkscape": 1,
    # KDE: apps independientes (incluye kdeconnect, que es solo una app)
    "kdeconnect": 1, "juk": 1, "dragonplayer": 1, "kamera": 1, "konqueror": 1,
    "akregator": 1, "kmail": 1, "korganizer": 1, "kontact": 1, "kaddressbook": 1,
    "kwalletmanager": 1, "kmag": 1, "kmousetool": 1, "kmouth": 1, "kontrast": 1,
    "sweeper": 1, "khelpcenter": 1, "keditbookmarks": 1, "kcolorchooser": 1,
    "kolourpaint": 1, "kget": 1, "krdc": 1, "krfb": 1, "kfind": 1, "ktimer": 1,
    "kalendar": 1,
    # === Nivel 2 (medio riesgo) — apps por defecto / metapaquetes ===
    "dolphin": 2, "konsole": 2, "kate": 2, "kwrite": 2, "okular": 2,
    "gwenview": 2, "ark": 2, "spectacle": 2, "kcalc": 2,
    "bluedevil": 2, "plasma-discover": 2, "plasma-welcome": 2,
    "akonadi-server": 2, "kdepim-runtime": 2,
    "gnome-tweaks": 2, "gnome-shell-extensions": 2,
    "gnome-music": 2, "gnome-clocks": 2, "gnome-calculator": 2,
    "gnome-text-editor": 2, "gedit": 2, "simple-scan": 2, "evince": 2,
    "remmina": 2, "vinagre": 2, "gnome-characters": 2, "gnome-font-viewer": 2,
    # === Nivel 3 (alto riesgo) — núcleo del escritorio/sesión ===
    "plasma-desktop": 3, "plasma-workspace": 3, "kwin": 3, "kwin-common": 3,
    "systemsettings": 3, "plasma-pa": 3, "plasma-nm": 3, "plasma-taskmanager": 3,
    "sddm": 3, "xdg-desktop-portal-kde": 3,
    "gnome-shell": 3, "gnome-session": 3, "gdm3": 3, "mutter": 3,
    "xdg-desktop-portal-gnome": 3,
    "pipewire": 3, "wireplumber": 3,
}

BLOATWARE_LEVEL_LABELS = {
    1: "Riesgo bajo (seguro de eliminar)",
    2: "Riesgo medio (precaución)",
    3: "Riesgo alto (puede romper el escritorio)",
}


class PackageManager:
    """High-level package operations."""

    def list_installed(self, include_versions: bool = True) -> List[Package]:
        """Enumerate all installed packages via dpkg-query.

        Returns an empty list (and logs a warning) if dpkg-query is missing.
        """
        query = shutil.which("dpkg-query")
        if not query:
            log.warning("dpkg-query no está disponible")
            return []
        try:
            proc = subprocess.run(
                [query, "-W", "-f=${Package}\t${Version}\t${Status}\\n"],
                capture_output=True, text=True, timeout=60,
            )
        except (subprocess.TimeoutExpired, OSError) as exc:
            log.error("Falló dpkg-query: %s", exc)
            return []

        packages: List[Package] = []
        for line in proc.stdout.splitlines():
            if not line.strip():
                continue
            parts = line.split("\t")
            if len(parts) < 3:
                continue
            name, version = parts[0], parts[1]
            # Only include packages actually installed (dpkg lists some
            # half-configured/deinstalled states).
            if "install ok installed" not in parts[2]:
                continue
            packages.append(Package(name=name, version=version, installed=True))
        packages.sort(key=lambda p: p.name.lower())
        return packages

    def installed_names(self) -> set:
        return {p.name for p in self.list_installed()}

    @staticmethod
    def _recover_dpkg() -> None:
        """Recover from a previously interrupted dpkg/apt run (best-effort).

        Standard Debian recovery: configure any half-installed packages so the
        next apt operation does not fail on a broken state.
        """
        try:
            run_root(["dpkg", "--configure", "-a"], timeout=600, env=APT_ENV)
        except Exception as exc:  # noqa: BLE001
            log.warning("dpkg --configure -a (recuperación) falló: %s", exc)

    def remove_packages(self, names: List[str], purge: bool = True) -> Dict:
        """Remove the given packages via apt-get (with purge).

        The UI must collect explicit confirmation *before* calling this; this
        method performs the destructive action without further interaction.
        """
        if not names:
            return {"removed": []}
        self._recover_dpkg()
        cmd = ["apt-get", "remove", "-y", *APT_CONFFILE_OPTS]
        if purge:
            cmd.append("--purge")
        cmd.extend(names)
        run_root(cmd, timeout=900, env=APT_ENV)
        log.info("Eliminados paquetes: %s", ", ".join(names))
        return {"removed": names}

    def install_packages(self, names: List[str]) -> Dict:
        """Install the given packages via apt-get (fully non-interactive)."""
        if not names:
            return {"installed": []}
        self._recover_dpkg()
        run_root(["apt-get", "update"], timeout=300, env=APT_ENV)
        run_root(
            ["apt-get", "install", "-y", *APT_CONFFILE_OPTS, *names],
            timeout=1800, env=APT_ENV,
        )
        log.info("Instalados paquetes: %s", ", ".join(names))
        return {"installed": names}

    def describe_for_removal(self, names: List[str]) -> Dict:
        """Return a summary of what would be affected, for the confirmation UI.

        Uses ``apt-get --dry-run remove`` (which needs no changes) to show the
        packages that would be removed and the space freed.
        """
        if not names:
            return {"affected": [], "summary": ""}
        _, stdout, _ = run_root(["apt-get", "-s", "remove", "--purge", *names],
                                timeout=120, env=APT_ENV)
        return {"affected": names, "summary": stdout}
