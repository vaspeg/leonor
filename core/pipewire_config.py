"""PipeWire configuration management (sample rate and buffer size).

PipeWire is configured through a per-user config drop-in fragment.  We write a
single file ``~/.config/pipewire/pipewire.conf.d/99-custom.conf`` that sets
``default.clock.rate`` and ``default.clock.quantum`` (and, for the min/max
range, ``default.clock.min-quantum`` / ``max-quantum`` so the new quantum is
honored even if an application requests a different one).

Changes are plain user files (no root required), so they are applied directly.
After writing we ask PipeWire to reload so the setting takes effect
immediately, but the file itself guarantees persistence across reboots.
"""
from __future__ import annotations

import logging
import subprocess
from pathlib import Path
from typing import Dict, List

log = logging.getLogger("leonor.pipewire_config")

CONF_DIR = Path.home() / ".config" / "pipewire" / "pipewire.conf.d"
CONF_FILE = CONF_DIR / "99-custom.conf"

# WirePlumber 0.5 (Debian 13) reads its own settings from here; PipeWire's
# ``default.clock.quantum`` is only a *default* and can be re-negotiated, so we
# also write the WP settings to reliably FIX the quantum across reboots.
WP_DIR = Path.home() / ".config" / "wireplumber" / "main.lua.d"
WP_FILE = WP_DIR / "99-quantum.lua"

SAMPLE_RATES = [44100, 48000, 88200, 96000, 176400, 192000]
QUANTUM_MIN = 32
QUANTUM_MAX = 2048

# Recommended quantum values (samples) for the slider/list.
QUANTUM_STEPS = [32, 64, 96, 128, 256, 512, 1024, 2048]


class PipeWireConfig:
    """Reads and writes the user's PipeWire tuning fragment."""

    def __init__(self) -> None:
        self.conf_file = CONF_FILE
        self.wp_file = WP_FILE

    # -- read/parse --------------------------------------------------------

    def current(self) -> Dict[str, int]:
        """Parse the user config file and return current rate/quantum.

        Defaults: 48000 Hz and 1024 samples (PipeWire's own defaults) if the
        file does not exist or does not set the values.  Prefers the WirePlumber
        settings file when present (it is authoritative in Debian 13).
        """
        rate = 48000
        quantum = 1024
        text = ""
        # Prefer WirePlumber settings (Debian 13), fall back to pipewire.conf.d.
        for path in (self.wp_file, self.conf_file):
            if path.exists():
                text = path.read_text("utf-8", errors="replace")
                if text.strip():
                    break
        if text:
            import re

            m = re.search(r"default\.clock\.rate\s*=\s*(\d+)", text)
            if m:
                rate = int(m.group(1))
            m = re.search(r"default\.clock\.quantum\s*=\s*(\d+)", text)
            if m:
                quantum = int(m.group(1))
        return {"rate": rate, "quantum": quantum}

    # -- write -------------------------------------------------------------

    def apply(self, rate: int, quantum: int) -> Dict:
        """Write the tuning fragment and request PipeWire to reload.

        The ``min-quantum``/``max-quantum`` are pinned to ``quantum`` so the
        chosen buffer is actually used (this is the documented way to force a
        fixed quantum).
        """
        # Validate inputs defensively.
        rate = int(rate)
        quantum = int(quantum)
        if rate < 8000 or rate > 384000:
            raise ValueError(f"Frecuencia de muestreo no válida: {rate}")
        if quantum < QUANTUM_MIN or quantum > QUANTUM_MAX:
            raise ValueError(f"Tamaño de búfer fuera de rango: {quantum}")

        # PipeWire fragment (sets the *default* clock values).
        pw_content = (
            "# Generado por Leonor — GNU/Linux Audio Optimizer\n"
            "context.properties = {\n"
            f"    default.clock.rate        = {rate}\n"
            f"    default.clock.quantum     = {quantum}\n"
            f"    default.clock.min-quantum = {quantum}\n"
            f"    default.clock.max-quantum = {quantum}\n"
            "}\n"
        )

        # WirePlumber 0.5 settings (authoritative in Debian 13; this is what
        # actually FIXES the quantum so it survives reboots and re-negotiation).
        wp_content = (
            "-- Generado por Leonor — GNU/Linux Audio Optimizer\n"
            "wireplumber.settings = {\n"
            f"  default.clock.rate = {rate}\n"
            f"  default.clock.quantum = {quantum}\n"
            f"  default.clock.min-quantum = {quantum}\n"
            f"  default.clock.max-quantum = {quantum}\n"
            "}\n"
        )

        CONF_DIR.mkdir(parents=True, exist_ok=True)
        WP_DIR.mkdir(parents=True, exist_ok=True)
        backup = self.conf_file.read_text("utf-8") if self.conf_file.exists() else ""
        try:
            self.conf_file.write_text(pw_content, "utf-8")
            self.wp_file.write_text(wp_content, "utf-8")
        except OSError as exc:
            raise OSError(f"No se pudo escribir la configuración de PipeWire: {exc}") from exc

        reloaded = self._reload()
        log.info("Configuración PipeWire aplicada: rate=%d quantum=%d (reloaded=%s)",
                 rate, quantum, reloaded)
        return {"rate": rate, "quantum": quantum, "backup": backup, "reloaded": reloaded}

    # -- reload service ----------------------------------------------------

    @staticmethod
    def _reload() -> bool:
        """Ask the user's PipeWire daemon to reload its configuration.

        Uses ``systemctl --user restart`` which is the most reliable way to
        pick up config changes without a full logout.  Returns True on success.
        """
        try:
            subprocess.run(
                ["systemctl", "--user", "restart", "pipewire", "wireplumber"],
                capture_output=True, text=True, timeout=15, check=False,
            )
            return True
        except (OSError, subprocess.TimeoutExpired) as exc:
            log.warning("No se pudo recargar PipeWire: %s", exc)
            return False

    # -- helper for UI -----------------------------------------------------

    def available_rates(self) -> List[int]:
        return SAMPLE_RATES

    def available_quantum_steps(self) -> List[int]:
        return QUANTUM_STEPS
