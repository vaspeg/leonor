"""System status inspection for the optimization dashboard.

This module reads the *current* state of the machine without modifying
anything.  Its output drives the red/green semaphore light on the main panel:
if any critical check fails, the light is red and the list of problems is
shown.

Checks are grouped into "critical" (required for the green light) and
"informational" (reported but not blocking).  Each check returns a
:class:`CheckResult` with a status, a message, and structured data suitable
for both the UI and the DeepSeek diagnostic assistant.
"""
from __future__ import annotations

import grp
import os
import pwd
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List

try:
    import resource
except ImportError:  # pragma: no cover (non-POSIX)
    resource = None  # type: ignore[assignment]

LIMITS_DIR = Path("/etc/security/limits.d")
SYSTEMD_USER_LIMITS = Path("/etc/systemd/user.conf.d/99-leonor-limits.conf")
PIPEWIRE_CONF_DIR = Path.home() / ".config" / "pipewire"


@dataclass
class CheckResult:
    """The outcome of a single system check."""

    check_id: str
    title: str
    ok: bool
    critical: bool
    message: str
    details: Dict[str, str] = field(default_factory=dict)


class SystemState:
    """Collects the state of all parameters relevant to realtime audio."""

    def __init__(self) -> None:
        self._user = os.environ.get("USER") or os.environ.get("LOGNAME") or pwd.getpwuid(os.getuid()).pw_name
        from .config import AppConfig
        self._config = AppConfig()

    # -- low-level helpers -------------------------------------------------

    def _run(self, argv, timeout: int = 10) -> str:
        try:
            proc = subprocess.run(
                argv, capture_output=True, text=True, timeout=timeout
            )
            return proc.stdout.strip()
        except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
            return ""

    def _read(self, path: Path) -> str:
        try:
            return path.read_text("utf-8", errors="replace")
        except OSError:
            return ""

    # -- check helpers -----------------------------------------------------

    def _user_groups(self) -> List[str]:
        """Return the current process's group names (authoritative).

        Uses :func:`os.getgroups` (the actual supplementary groups of this
        process) plus the primary gid, rather than parsing /etc/group.  This is
        the reliable signal of whether the running session actually has the
        `audio`/`pipewire` memberships (group changes require a re-login, so a
        stale session would correctly report them as absent).
        """
        names = []
        try:
            gids = list(os.getgroups()) or []
            gids.append(os.getgid())
            for gid in gids:
                try:
                    names.append(grp.getgrgid(gid).gr_name)
                except KeyError:
                    pass
        except OSError:
            pass
        return names

    def _limits_content(self) -> str:
        parts = []
        if LIMITS_DIR.exists():
            for f in sorted(LIMITS_DIR.iterdir()):
                if f.is_file() and f.suffix == ".conf":
                    parts.append(f"# {f.name}\n{self._read(f)}")
        return "\n".join(parts)

    def _check_limits(self) -> CheckResult:
        content = self._limits_content().lower()
        rtprio = "@audio" in content and "rtprio" in content
        memlock = "@audio" in content and "memlock" in content
        nice = "@audio" in content and "nice" in content
        ok = rtprio and memlock and nice
        msg = (
            "Límites de tiempo real configurados correctamente."
            if ok
            else "Faltan límites rtprio/memlock/nice para @audio."
        )
        return CheckResult(
            "limits", "Límites de recursos (limits.d)", ok, True, msg,
            {"rtprio": str(rtprio), "memlock": str(memlock), "nice": str(nice)},
        )

    def _check_groups(self) -> CheckResult:
        groups = self._user_groups()
        in_audio = "audio" in groups
        in_pipewire = "pipewire" in groups
        ok = in_audio and in_pipewire
        msg = (
            "El usuario pertenece a los grupos audio y pipewire."
            if ok
            else "El usuario aún no está en los grupos audio/pipewire en esta sesión. "
                 "Si ya optimizó, cierre sesión y vuelva a entrar."
        )
        return CheckResult(
            "groups", "Grupos del usuario", ok, True, msg,
            {"groups": ",".join(groups), "audio": str(in_audio), "pipewire": str(in_pipewire)},
        )

    def _check_effective_limits(self) -> CheckResult:
        """Recommended: the RT/memlock limits are active in THIS session.

        A ``limits.d`` file only takes effect after a new login (pam_limits) and
        systemd user services need ``DefaultLimit*`` in user.conf.  Reading the
        current process limits tells the user whether a re-login is still
        pending, instead of silently reporting success.
        """
        if resource is None or not hasattr(resource, "RLIMIT_RTPRIO"):
            return CheckResult(
                "limits_effective", "Límites efectivos de la sesión", True, False,
                "No se pudieron leer los límites efectivos en este sistema.", {},
            )

        rtprio = resource.getrlimit(resource.RLIMIT_RTPRIO)[0]
        memlock = resource.getrlimit(resource.RLIMIT_MEMLOCK)[0]
        infinity = getattr(resource, "RLIM_INFINITY", -1)

        rt_ok = rtprio == infinity or rtprio >= 95
        mem_ok = memlock == infinity or memlock >= 4 * 1024 ** 3
        ok = rt_ok and mem_ok

        rt_txt = "unlimited" if rtprio == infinity else str(rtprio)
        mem_txt = "unlimited" if memlock == infinity else f"{memlock // (1024 * 1024)} MiB"
        if ok:
            msg = f"Límites efectivos activos en la sesión (rtprio={rt_txt}, memlock={mem_txt})."
        else:
            msg = (
                f"Los límites aún no están activos en esta sesión "
                f"(rtprio={rt_txt}, memlock={mem_txt}). "
                "Cierre sesión y vuelva a entrar para aplicarlos."
            )
        return CheckResult(
            "limits_effective", "Límites efectivos de la sesión", ok, False, msg,
            {"rtprio": rt_txt, "memlock": mem_txt},
        )

    def _check_systemd_limits(self) -> CheckResult:
        """Recommended: systemd --user grants RT/memlock to its services."""
        ok = SYSTEMD_USER_LIMITS.exists() and "DefaultLimitRTPRIO" in self._read(SYSTEMD_USER_LIMITS)
        msg = (
            "Límites RT configurados para systemd --user (PipeWire y apps del escritorio)."
            if ok
            else "Faltan límites para systemd --user (se aplican con 'Optimizar sistema')."
        )
        return CheckResult("systemd_limits", "Límites de systemd --user", ok, False, msg, {})

    def _check_kernel(self) -> CheckResult:
        """Critical: kernel boot parameters for realtime audio.

        Only checks what we can actually control and apply via GRUB: the presence
        of ``threadirqs`` (and ``preempt=full``) on the running kernel command
        line.  The *RT kernel package* is a separate, optional, recommended check
        (see :meth:`_check_rt_kernel`), because it requires a package install and
        a different boot entry.
        """
        cmdline = self._read(Path("/proc/cmdline"))
        has_threadirqs = "threadirqs" in cmdline
        has_preempt = "preempt=full" in cmdline or "preempt" in cmdline
        ok = has_threadirqs
        msg = (
            "Parámetros de arranque (threadirqs) activos."
            if ok
            else "Falta 'threadirqs' en la línea de arranque del kernel actual."
        )
        return CheckResult(
            "kernel", "Parámetros de arranque del kernel", ok, True, msg,
            {
                "threadirqs": str(has_threadirqs),
                "preempt": str(has_preempt),
                "cmdline": cmdline,
            },
        )

    def _check_rt_kernel(self) -> CheckResult:
        """Recommended: a low-latency/RT kernel is installed.

        This is optional (generic kernels still benefit from threadirqs+preempt),
        so it is reported as a recommendation (yellow), not a hard failure.
        """
        release = self._run(["uname", "-r"])
        is_rt = any(k in release for k in ("rt", "realtime", "lowlatency", "low-latency"))
        msg = (
            f"Kernel de baja latencia/RT activo ({release})."
            if is_rt
            else f"Kernel genérico ({release}). Para mínima latencia, instale 'linux-image-rt-amd64'."
        )
        return CheckResult("rt_kernel", "Kernel de baja latencia/RT", is_rt, False, msg,
                           {"release": release, "is_rt": str(is_rt)})

    def _check_pipewire(self) -> CheckResult:
        running = self._run(["pgrep", "-x", "pipewire"]) != ""
        wp_running = self._run(["pgrep", "-x", "wireplumber"]) != ""
        ok = running and wp_running
        msg = (
            "PipeWire y WirePlumber en ejecución."
            if ok
            else "PipeWire o WirePlumber no están en ejecución."
        )
        return CheckResult(
            "pipewire", "Servicios PipeWire/WirePlumber", ok, True, msg,
            {"pipewire": str(running), "wireplumber": str(wp_running)},
        )

    def _check_cpu_governor(self) -> CheckResult:
        """Informational: report the current CPU governor / power profile.

        This is *not* a pass/fail recommendation anymore: the user manages the
        energy profile on demand (e.g. via KDE/GNOME or the app's own button),
        so we simply report the current state and always mark it ``ok`` (it is
        not a deficiency — a user may legitimately prefer power-saver).
        """
        governor = ""
        for policy in Path("/sys/devices/system/cpu/cpu0/cpufreq").glob("scaling_governor"):
            governor = self._read(policy).strip()

        # Prefer the friendly power profile name if powerprofilesctl works.
        label = governor or "desconocido"
        try:
            from . import power_profile as _pp

            cur = _pp.current_profile()
            if cur.ok and cur.profile:
                label = cur.profile
        except Exception:
            pass

        msg = f"Perfil de energía / gobernador: {label}."
        return CheckResult("governor", "Perfil de energía", True, False, msg,
                           {"governor": governor or "desconocido", "profile": label})

    def _check_rtirq(self) -> CheckResult:
        """Recommended: audio IRQ prioritization (rtirq-like) is configured.

        Our optimizer installs a helper + systemd service that sets ``chrt -f``
        on audio-related IRQ threads, and writes a marker file.  We also accept
        the presence of the classic ``rtirq`` package/config.
        """
        has_rtirq = (
            os.path.exists("/etc/pro-audio-irq.conf")
            or os.path.exists("/usr/local/sbin/pro-audio-irq-prio")
            or os.path.exists("/etc/default/rtirq")
            or any(LIMITS_DIR.glob("*rtirq*"))
        )
        msg = (
            "Priorización de IRQ de audio configurada."
            if has_rtirq
            else "No se detectó priorización de IRQ de audio (se aplica con 'Optimizar sistema')."
        )
        return CheckResult("rtirq", "Priorización de IRQ de audio", has_rtirq, False, msg, {})

    def _check_sysctl(self) -> CheckResult:
        """Recommended: swappiness and inotify watch limits for audio work."""
        sysctl_file = Path("/etc/sysctl.d/99-pro-audio.conf")
        content = self._read(sysctl_file).lower()
        swappiness = "swappiness" in content
        inotify = "inotify.max_user_watches" in content
        ok = swappiness and inotify
        msg = (
            "Parámetros sysctl (swappiness/inotify) configurados."
            if ok
            else "Faltan ajustes sysctl (vm.swappiness / fs.inotify.max_user_watches)."
        )
        return CheckResult(
            "sysctl", "Ajustes sysctl", ok, False, msg,
            {"swappiness": str(swappiness), "inotify": str(inotify)},
        )

    def _check_udev_dma_latency(self) -> CheckResult:
        """Recommended: udev rule granting audio group access to cpu_dma_latency."""
        udev_file = Path("/etc/udev/rules.d/99-cpu-dma-latency.rules")
        ok = udev_file.exists()
        content = self._read(udev_file)
        has_audio = "audio" in content and "cpu_dma_latency" in content
        ok = ok and has_audio
        msg = (
            "Regla udev de cpu_dma_latency configurada."
            if ok
            else "Falta la regla udev de cpu_dma_latency (reduce latencia de CPU)."
        )
        return CheckResult("udev_dma", "Regla udev cpu_dma_latency", ok, False, msg, {})

    def _check_jack_bridge(self) -> CheckResult:
        """Recommended: JACK apps are bridged to PipeWire (pw-jack unnecessary)."""
        jack_conf = Path("/etc/ld.so.conf.d/0-pipewire-jack.conf")
        ok = jack_conf.exists() and bool(self._read(jack_conf).strip())
        msg = (
            "Puente JACK↔PipeWire activo (pw-jack ya no es necesario)."
            if ok
            else "No se detectó el puente JACK↔PipeWire (se aplica con 'Optimizar sistema')."
        )
        return CheckResult("jack_bridge", "Puente JACK↔PipeWire", ok, False, msg, {})

    # -- aggregate ---------------------------------------------------------

    def check_all(self) -> List[CheckResult]:
        """Run all checks and return the full ordered list."""
        return [
            self._check_groups(),
            self._check_limits(),
            self._check_effective_limits(),
            self._check_kernel(),
            self._check_pipewire(),
            self._check_cpu_governor(),
            self._check_rt_kernel(),
            self._check_rtirq(),
            self._check_sysctl(),
            self._check_udev_dma_latency(),
            self._check_jack_bridge(),
            self._check_systemd_limits(),
        ]

    def summarize(self) -> Dict:
        """Return a dict with overall status plus the list of results.

        The top-level ``status`` is one of:

          * ``"green"``  — all critical AND recommended checks pass (optimal).
          * ``"yellow"`` — all critical checks pass, but some *recommended*
            tweaks are missing (e.g. CPU governor not set to performance).
          * ``"red"``    — at least one critical check fails.

        ``optimized`` is kept for backwards compatibility (True only when
        critical checks pass, i.e. green or yellow).

        The dict is trivially JSON-serializable and is exactly what is sent to
        the DeepSeek API for assisted diagnostics.
        """
        results = self.check_all()

        # Exclude *informational/recommended* checks the user dismissed, so they
        # stop appearing every time (optional).  Critical checks are never hidden.
        dismissed = self._config.dismissed_checks()
        visible = [
            r for r in results
            if r.critical or r.check_id not in dismissed
        ]

        critical = [r for r in visible if r.critical]
        recommended = [r for r in visible if not r.critical]

        critical_ok = all(r.ok for r in critical)
        recommended_ok = all(r.ok for r in recommended)

        if critical_ok and recommended_ok:
            status = "green"
        elif critical_ok:
            status = "yellow"
        else:
            status = "red"

        return {
            "status": status,
            "optimized": critical_ok,  # backwards-compatible
            "problems": [r.message for r in visible if not r.ok],
            "critical_problems": [r.message for r in visible if r.critical and not r.ok],
            "recommended_missing": [r.message for r in visible if not r.critical and not r.ok],
            "checks": [
                {
                    "id": r.check_id,
                    "title": r.title,
                    "ok": r.ok,
                    "critical": r.critical,
                    "message": r.message,
                    "details": r.details,
                }
                for r in visible
            ],
        }

    def dismiss_check(self, check_id: str) -> None:
        """Dismiss (hide) a recommended check so it no longer appears."""
        self._config.dismiss_check(check_id)

    def undismiss_check(self, check_id: str) -> None:
        self._config.undismiss_check(check_id)
