"""System optimization engine.

This module turns the "Optimize" button into a sequence of reversible,
audited actions:

1. Add the current user to the ``audio`` and ``pipewire`` groups.
2. Write/refresh ``/etc/security/limits.d/99-pro-audio.conf`` with rtprio,
   memlock and nice limits for the ``@audio`` group.
3. Ensure ``threadirqs`` (and optionally ``preempt=full``) are present on the
   kernel command line via GRUB.
4. Recommend (and optionally install) a low-latency/RT kernel.

Every mutation:
- is executed through :func:`core.privilege.run_root` (pkexec),
- is recorded in the :class:`ChangeLog` for later reversal,
- can be reverted via :meth:`Optimizer.revert` which restores backups and
  removes what was created.
"""
from __future__ import annotations

import logging
import os
import re
from typing import Dict, List

from .logging_setup import ChangeLog
from .privilege import PrivilegeError, run_root, write_root_file
from .system_state import SystemState

log = logging.getLogger("leonor.optimizer")

LIMITS_PATH = "/etc/security/limits.d/99-pro-audio.conf"
SYSTEMD_USER_LIMITS = "/etc/systemd/user.conf.d/99-leonor-limits.conf"
GRUB_DEFAULT = "/etc/default/grub"
JACK_CONF = "/etc/ld.so.conf.d/0-pipewire-jack.conf"
RT_PACKAGE = "linux-image-rt-amd64"

# Path to the consolidated privileged shell script. It is invoked once with
# ``bash`` under a single pkexec call, so the user only authenticates ONCE
# instead of once per operation.
_OPTIMIZE_SCRIPT = os.path.join(os.path.dirname(__file__), "optimize.sh")

# Content of the limits file we manage.  ``@audio`` grants members of the audio
# group realtime capabilities without requiring root.
LIMITS_CONTENT = """\
# Managed by Leonor — GNU/Linux Audio Optimizer. Edits here may be overwritten.
@audio   -  rtprio     95
@audio   -  memlock    unlimited
@audio   -  nice       -19
"""


class Optimizer:
    """Applies and reverts realtime audio optimizations."""

    def __init__(self) -> None:
        self.changelog = ChangeLog()
        self.state = SystemState()

    # -- individual actions ------------------------------------------------

    def add_user_to_groups(self) -> Dict:
        """Add the current user to the audio and pipewire groups."""
        user = self.state._user
        added: List[str] = []
        for group in ("audio", "pipewire"):
            run_root(["usermod", "-aG", group, user])
            added.append(group)
            self.changelog.add("add_user_group", f"user:{user}->{group}",
                              f"Añadir {user} al grupo {group}")
        # A logout/login is required for group changes to take effect.
        return {"groups": added, "requires_relogin": True}

    def write_limits(self) -> Dict:
        """Write the realtime resource limits file."""
        # Before overwriting, back up any existing file for later revert.
        backup = self._read_privileged_file(LIMITS_PATH)
        write_root_file(LIMITS_PATH, LIMITS_CONTENT)
        self.changelog.add("write_limits", LIMITS_PATH,
                           "Escribir límites de tiempo real", backup=backup)
        return {"path": LIMITS_PATH}

    def enable_threadirqs(self) -> Dict:
        """Ensure threadirqs/preempt are on the GRUB command line."""
        cmdline = self._read_privileged_file(GRUB_DEFAULT)
        backup = cmdline
        changed = False
        new = cmdline

        # Match GRUB_CMDLINE_LINUX_DEFAULT="..." and add threadirqs/preempt.
        m = re.search(r'GRUB_CMDLINE_LINUX_DEFAULT="([^"]*)"', new)
        if m:
            current = m.group(1)
            flags = current.split()
            for flag in ("threadirqs", "preempt=full"):
                if flag not in flags:
                    flags.append(flag)
                    changed = True
            new = new.replace(m.group(0),
                              f'GRUB_CMDLINE_LINUX_DEFAULT="{" ".join(flags)}"')
        else:
            # Append a fresh line if the variable isn't present.
            new = new.rstrip() + '\nGRUB_CMDLINE_LINUX_DEFAULT="threadirqs preempt=full"\n'
            changed = True

        if changed:
            write_root_file(GRUB_DEFAULT, new)
            # Regenerate GRUB config so the change survives a reboot.
            run_root(["update-grub"], timeout=300)
            self.changelog.add("modify_grub", GRUB_DEFAULT,
                               "Añadir threadirqs/preempt a la línea de arranque",
                               backup=backup)
        return {"changed": changed}

    def install_rt_kernel(self) -> Dict:
        """Install the low-latency/RT kernel meta-package.

        This can be heavy and requires network; it's offered separately so the
        user can opt out.  We use ``apt-get install --no-install-recommends``
        to keep the footprint small.
        """
        run_root(["apt-get", "update"], timeout=300)
        run_root(["apt-get", "install", "-y", "--no-install-recommends", RT_PACKAGE],
                 timeout=1200)
        self.changelog.add("install_rt_kernel", RT_PACKAGE,
                           "Instalar kernel de baja latencia/RT")
        return {"package": RT_PACKAGE}

    # -- high-level flow ---------------------------------------------------

    def optimize(self, install_kernel: bool = False) -> Dict:
        """Apply all optimizations with a SINGLE pkexec authentication.

        The consolidated ``optimize.sh`` script performs groups + limits + grub
        atomically under one root process, so the user only enters their
        password once (instead of once per operation).

        The (optional) RT kernel install still runs through a separate pkexec
        call because it is the slowest, most invasive step and is opt-in.
        """
        results: Dict = {}
        log.info("Starting optimization (install_kernel=%s)", install_kernel)

        user = self.state._user

        # Snapshot the current GRUB and JACK-bridge content (for later revert).
        grub_backup = self._read_privileged_file(GRUB_DEFAULT)
        jack_backup = self._read_privileged_file(JACK_CONF)

        # Single privileged call running the consolidated script.
        if os.path.isfile(_OPTIMIZE_SCRIPT):
            _, stdout, stderr = run_root(
                ["bash", _OPTIMIZE_SCRIPT, user], timeout=600
            )
            log.info("Script de optimización salida: %s", stdout.strip())
            results["groups"] = {"groups": ["audio", "pipewire"], "requires_relogin": True}
            results["limits"] = {"path": LIMITS_PATH}
            results["grub"] = {"changed": True}
        else:
            # Fallback (desarrollo): ejecutar los pasos individuales.
            log.warning("Script de optimización no encontrado; usando pasos individuales")
            results["groups"] = self.add_user_to_groups()
            results["limits"] = self.write_limits()
            results["grub"] = self.enable_threadirqs()
            grub_backup = ""  # individual steps already backed up their own

        # Record the GRUB modification for later revert.
        if results["grub"].get("changed"):
            self.changelog.add(
                "modify_grub", GRUB_DEFAULT,
                "Añadir threadirqs/preempt a la línea de arranque",
                backup=grub_backup,
            )
            self.changelog.add("write_limits", LIMITS_PATH,
                               "Escribir límites de tiempo real",
                               backup=self._read_privileged_file(LIMITS_PATH))
            self.changelog.add("write_systemd_limits", SYSTEMD_USER_LIMITS,
                               "Límites RT para systemd --user",
                               backup=self._read_privileged_file(SYSTEMD_USER_LIMITS))
            self.changelog.add("add_user_group", f"user:{user}->audio",
                               f"Añadir {user} al grupo audio")
            self.changelog.add("add_user_group", f"user:{user}->pipewire",
                               f"Añadir {user} al grupo pipewire")
            self.changelog.add("write_jack_bridge", JACK_CONF,
                               "Activar puente JACK↔PipeWire (pw-jack)",
                               backup=jack_backup)

        if install_kernel:
            results["kernel"] = self.install_rt_kernel()

        results["requires_reboot"] = results.get("grub", {}).get("changed", False) or install_kernel
        results["requires_relogin"] = results["groups"]["requires_relogin"]
        log.info("Optimization complete: %s", results)
        return results

    def revert(self) -> List[str]:
        """Revert all recorded changes (best-effort) and return what was done."""
        log.info("Reverting optimizations")
        undone: List[str] = []
        # Process oldest-first so nested dependencies are undone sanely.
        for entry in reversed(self.changelog.entries()):
            action = entry["action"]
            try:
                if action == "write_limits":
                    # Restore the original file content if it existed.
                    if entry.get("backup") is not None:
                        write_root_file(entry["target"], entry["backup"])
                        undone.append(f"Restaurado {entry['target']}")
                    else:
                        run_root(["rm", "-f", entry["target"]])
                        undone.append(f"Eliminado {entry['target']}")
                elif action == "modify_grub":
                    write_root_file(entry["target"], entry["backup"])
                    run_root(["update-grub"], timeout=300)
                    undone.append(f"Restaurado {entry['target']}")
                elif action == "install_rt_kernel":
                    # Reverting a kernel install is intentionally not done
                    # automatically; note it for the user.
                    undone.append(f"No se desinstaló {entry['target']} (manual)")
                elif action == "write_systemd_limits":
                    if entry.get("backup"):
                        write_root_file(entry["target"], entry["backup"])
                        undone.append(f"Restaurado {entry['target']}")
                    else:
                        run_root(["rm", "-f", entry["target"]])
                        undone.append(f"Eliminado {entry['target']}")
                elif action == "write_jack_bridge":
                    if entry.get("backup"):
                        write_root_file(entry["target"], entry["backup"])
                        undone.append(f"Restaurado {entry['target']}")
                    else:
                        run_root(["rm", "-f", entry["target"]])
                        undone.append(f"Eliminado {entry['target']}")
                    run_root(["ldconfig"], timeout=120)
                    undone.append("ldconfig actualizado")
                elif action == "add_user_group":
                    target = entry["target"]  # "user:X->GROUP"
                    user, grp = target.removeprefix("user:").split("->")
                    run_root(["gpasswd", "-d", user, grp])
                    undone.append(f"Eliminado {user} del grupo {grp}")
            except PrivilegeError as exc:
                log.error("Revert failed for %s: %s", action, exc)
                undone.append(f"FALLO al revertir {entry['target']}: {exc}")
        self.changelog.clear()
        return undone

    # -- helpers -----------------------------------------------------------

    @staticmethod
    def _read_privileged_file(path: str) -> str:
        """Read a root-owned file's contents via a one-shot pkexec cat.

        Returns an empty string if the file does not exist or is unreadable.
        """
        try:
            _, stdout, _ = run_root(["cat", path])
            return stdout
        except PrivilegeError:
            return ""
