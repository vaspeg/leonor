"""Power profile management via power-profiles-daemon (powerprofilesctl).

KDE Plasma, GNOME and most modern desktops expose their "energy profile"
through ``power-profiles-daemon``, controlled by ``powerprofilesctl``.  Forcing
a CPU governor is NOT something the app should do automatically (heat, battery,
noise); instead we expose the *choice* to the user.

Profiles mapping (canonical ``powerprofilesctl`` names):

    performance   — maximum performance (CPU governor ``performance``).
    balanced      — default, dynamic (``schedutil``/``ondemand``).
    power-saver   — maximum energy savings (``powersave``).

This module wraps the CLI with graceful degradation: if
``power-profiles-daemon`` is not available, it falls back to ``cpupower`` for a
direct CPU governor toggle and reports that limitation.
"""
from __future__ import annotations

import logging
import re
import shutil
import subprocess
from dataclasses import dataclass
from typing import List

log = logging.getLogger("leonor.power_profile")

# Canonical profile names (powerprofilesctl) -> human-friendly labels.
PROFILES = [
    ("performance", "Rendimiento (performance)"),
    ("balanced", "Equilibrado (balanced)"),
    ("power-saver", "Ahorro de energía (power-saver)"),
]

# Governor used when falling back to cpupower for each logical profile.
_PROFILE_TO_GOVERNOR = {
    "performance": "performance",
    "balanced": "ondemand",   # or schedutil
    "power-saver": "powersave",
}


@dataclass
class PowerProfileResult:
    """Outcome of a profile query or change."""

    ok: bool
    profile: str = ""
    message: str = ""
    used_fallback: bool = False


def _has_powerprofilesctl() -> bool:
    return shutil.which("powerprofilesctl") is not None


def _has_cpupower() -> bool:
    return shutil.which("cpupower") is not None


def _run(argv: List[str], timeout: int = 15) -> subprocess.CompletedProcess:
    return subprocess.run(argv, capture_output=True, text=True, timeout=timeout)


def backend() -> str:
    """Return the active backend name: 'powerprofilesctl', 'cpupower', or 'none'."""
    if _has_powerprofilesctl():
        return "powerprofilesctl"
    if _has_cpupower():
        return "cpupower"
    return "none"


def available_profiles() -> List[str]:
    """Return the list of profile ids the backend supports.

    We use the canonical list of profiles (`performance`, `balanced`,
    `power-saver`) and only filter out ones the daemon explicitly reports as
    unavailable.  ``powerprofilesctl list`` output is version-dependent and
    includes per-profile sub-keys (``CpuDriver``, ``PlatformDriver``,
    ``Degraded``) that must NOT be treated as profiles, so we avoid parsing it
    as a source of profile names entirely.
    """
    canonical = [p for p, _ in PROFILES]
    if not _has_powerprofilesctl():
        return canonical

    try:
        proc = _run(["powerprofilesctl", "list"])
        text = proc.stdout
        available = []
        for pid in canonical:
            # A profile is unavailable only if it is absent from the list
            # output entirely.  Matching with a word boundary on the profile
            # name at the start of a line (with optional '*') avoids catching
            # sub-keys like 'CpuDriver'/'PlatformDriver'.
            if re.search(rf"^\s*\*?\s*{re.escape(pid)}\s*:", text, re.MULTILINE):
                available.append(pid)
        return available if available else canonical
    except (subprocess.SubprocessError, OSError) as exc:
        log.warning("powerprofilesctl list falló: %s", exc)
        return canonical


def current_profile() -> PowerProfileResult:
    """Return the currently active power profile."""
    if _has_powerprofilesctl():
        try:
            proc = _run(["powerprofilesctl", "get"])
            name = proc.stdout.strip()
            if name:
                return PowerProfileResult(True, profile=name, message=f"Perfil actual: {name}")
        except (subprocess.SubprocessError, OSError) as exc:
            log.warning("powerprofilesctl get falló: %s", exc)

    # Fallback: detect governor via cpupower or sysfs.
    gov = _current_governor()
    if gov:
        for profile, gover in _PROFILE_TO_GOVERNOR.items():
            if gover == gov:
                return PowerProfileResult(True, profile=profile,
                                          message=f"Perfil deducido: {profile} (gobernador {gov})",
                                          used_fallback=True)
    return PowerProfileResult(False, message="No se pudo determinar el perfil de energía.")


def set_profile(profile: str) -> PowerProfileResult:
    """Set the power profile to ``profile`` (performance/balanced/power-saver)."""
    profile = profile.strip().lower()

    if _has_powerprofilesctl():
        try:
            proc = _run(["powerprofilesctl", "set", profile])
            if proc.returncode == 0:
                return PowerProfileResult(True, profile=profile,
                                          message=f"Perfil cambiado a '{profile}'.")
            # Some versions need the driver to be active; retry is not necessary,
            # just report the error detail.
            detail = proc.stderr.strip() or proc.stdout.strip()
            return PowerProfileResult(False, profile=profile,
                                      message=f"Error al cambiar perfil: {detail}")
        except (subprocess.SubprocessError, OSError) as exc:
            log.warning("powerprofilesctl set falló: %s", exc)
            # fall through to cpupower fallback

    # Fallback: set the CPU governor directly via cpupower.
    governor = _PROFILE_TO_GOVERNOR.get(profile)
    if governor and _has_cpupower():
        try:
            proc = _run(["cpupower", "frequency-set", "-g", governor])
            if proc.returncode == 0:
                return PowerProfileResult(True, profile=profile,
                                          message=f"Gobernador cambiado a '{governor}' (sin power-profiles-daemon).",
                                          used_fallback=True)
            return PowerProfileResult(False, profile=profile,
                                      message=f"Error al cambiar gobernador: {proc.stderr.strip()}")
        except (subprocess.SubprocessError, OSError) as exc:
            return PowerProfileResult(False, profile=profile, message=str(exc))

    return PowerProfileResult(
        False, profile=profile,
        message="No hay backend disponible. Instale 'power-profiles-daemon' o 'linux-cpupower'."
    )


def _current_governor() -> str:
    """Best-effort read of the current CPU scaling governor from sysfs."""
    import glob

    for path in glob.glob("/sys/devices/system/cpu/cpu0/cpufreq/scaling_governor"):
        try:
            with open(path, "r") as f:
                return f.read().strip()
        except OSError:
            pass
    return ""
