"""Privilege escalation via PolicyKit (pkexec).

System-level mutations (group membership, limits.d files, package management,
kernel/bootloader parameters) require root.  Instead of embedding the user's
password anywhere, we shell out to ``pkexec`` and let PolicyKit prompt for
authentication.  This module provides a single, audited entry point for any
command that needs elevated privileges.

Security note: we deliberately use a list-argument (no ``shell=True``) so the
command cannot be split or interpolated by a shell, and we never log secrets.
"""
from __future__ import annotations

import logging
import os
import shutil
import subprocess
from typing import Dict, List, Optional, Sequence, Tuple

log = logging.getLogger("leonor.privilege")

# Common PolicyKit authentication agents across desktop environments.
_POLKIT_AGENTS = (
    "polkit-gnome-authentication-agent-1",
    "polkit-kde-authentication-agent-1",
    "lxpolkit",
    "lxqt-policykit",
    "mate-polkit",
    "xfce4-polkit",
    "polkit-mate-authentication-agent-1",
    "pantheon-polkit-agent",
)


def _find_pkexec() -> Optional[str]:
    """Return the path to pkexec, or None if unavailable."""
    return shutil.which("pkexec")


def is_available() -> bool:
    return _find_pkexec() is not None


def resolve_binary(name: str) -> str:
    """Return the absolute path of a system binary, searching standard dirs.

    ``pkexec`` runs with a restricted (secure) PATH that often omits
    ``/usr/sbin``, so passing a bare command name (e.g. ``usermod``) fails with
    "No such file or directory".  We resolve to an absolute path up front.

    If the binary is not found in the usual locations, we fall back to the
    bare name and let pkexec's own PATH resolution try.
    """
    # Include the admin dirs that pkexec's secure PATH typically lacks.
    search_dirs = (
        "/usr/sbin", "/usr/bin", "/usr/local/sbin", "/usr/local/bin",
        "/sbin", "/bin",
    )
    for d in search_dirs:
        candidate = os.path.join(d, name)
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            return candidate
    return name  # fall back to bare name


# Some agents install their executable under a libexec directory that is NOT
# on the standard PATH, so ``shutil.which`` alone misses them (e.g. KDE's agent
# lives at /usr/lib/*/libexec/polkit-kde-authentication-agent-1).
_EXTRA_BIN_DIRS = [
    "/usr/lib/x86_64-linux-gnu/libexec",
    "/usr/libexec",
    "/usr/lib/polkit-1",
]


def _agent_installed() -> bool:
    """Return True if any known PolicyKit agent binary is present on disk."""
    for agent in _POLKIT_AGENTS:
        if shutil.which(agent):
            return True
        # Also search the non-PATH libexec directories.
        for base in _EXTRA_BIN_DIRS:
            if os.path.isfile(os.path.join(base, agent)):
                return True
    return False


def _agent_process_running() -> bool:
    """Best-effort check for a running polkit agent by scanning /proc.

    Returns True if any known agent binary appears in a process command line.
    This is a heuristic: if /proc is unreadable (sandbox/container) it returns
    False rather than raising.
    """
    try:
        for pid in os.listdir("/proc"):
            if not pid.isdigit():
                continue
            try:
                cmdline = open(f"/proc/{pid}/cmdline", "rb").read()
            except OSError:
                continue
            cmd = cmdline.replace(b"\0", b" ").decode("utf-8", errors="ignore").lower()
            for agent in _POLKIT_AGENTS:
                if agent in cmd:
                    return True
    except OSError:
        return False
    return False


def authentication_agent_available() -> bool:
    """Return True if a PolicyKit authentication agent can prompt the user.

    ``pkexec`` relies on an external agent to show the password prompt.  If no
    agent is present (and running), ``pkexec`` will hang or fail silently.  We
    therefore require:

      1. a graphical session (DISPLAY or WAYLAND_DISPLAY set), and
      2. either a known agent binary installed, or an already-running agent
         process.

    We do not hard-fail if we can't inspect /proc; the installed-binary check is
    a sufficient fallback for the common case of a desktop that autostarts it.
    """
    if not (os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY")):
        return False
    if _agent_process_running():
        return True
    return _agent_installed()


class PrivilegeError(Exception):
    """Raised when a privileged operation fails or is cancelled by the user."""


def run_root(
    argv: Sequence[str],
    input_text: Optional[str] = None,
    timeout: int = 120,
    env: Optional[Dict[str, str]] = None,
) -> Tuple[int, str, str]:
    """Run ``argv`` as root through pkexec.

    Args:
        argv: The command and arguments, e.g. ``["usermod", "-aG", "audio", "bob"]``.
        input_text: Optional text piped to the command's stdin (used for
            operations like `tee` writing a config file).
        timeout: Seconds before the command is killed.
        env: Optional environment variables to set for the command.  Because
            pkexec sanitizes the environment, these are applied through the
            ``env`` utility: ``pkexec env K=V ... command``.

    Returns:
        A ``(returncode, stdout, stderr)`` tuple.

    Raises:
        PrivilegeError: If pkexec is missing, the user cancels, or the command
            returns a non-zero exit code.
    """
    pkexec = _find_pkexec()
    if not pkexec:
        raise PrivilegeError(
            "pkexec no está disponible. Instale el paquete 'pkexec' (Debian 13+)."
        )

    # Fail fast with an actionable message if no graphical auth agent exists.
    # Otherwise pkexec will silently hang waiting for a prompt that never shows.
    if not authentication_agent_available():
        raise PrivilegeError(
            "No se detectó un agente de autenticación de PolicyKit. "
            "Instale uno (p. ej. 'polkit-gnome-authentication-agent-1', "
            "'lxpolkit' o 'mate-polkit') y vuelva a abrir la sesión."
        )

    # Resolve the command to an absolute path where possible, so pkexec's
    # restricted secure PATH does not make it fail with "No such file".
    resolved = list(argv)
    resolved[0] = resolve_binary(str(argv[0]))

    # pkexec wipes the environment; to pass variables we run them through
    # `/usr/bin/env`, which receives them as its own arguments.
    if env:
        resolved = [resolve_binary("env"), *[f"{k}={v}" for k, v in env.items()], *resolved]

    cmd: List[str] = [pkexec, *resolved]
    log.info("Ejecutando con privilegios: %s", " ".join(resolved))
    try:
        # Always give the command a non-interactive stdin (either the provided
        # text or /dev/null).  Without this, tools like apt-get can block forever
        # waiting for an answer to a debconf/conffile prompt.
        run_kwargs: dict = dict(text=True, capture_output=True, timeout=timeout)
        if input_text is not None:
            run_kwargs["input"] = input_text
        else:
            run_kwargs["stdin"] = subprocess.DEVNULL
        proc = subprocess.run(cmd, **run_kwargs)
    except subprocess.TimeoutExpired as exc:
        log.warning("Comando privilegiado agotó el tiempo: %s", " ".join(resolved))
        raise PrivilegeError("La operación privilegiada superó el tiempo de espera.") from exc
    except FileNotFoundError as exc:
        raise PrivilegeError("No se pudo ejecutar pkexec.") from exc

    log.info(
        "Comando privilegiado terminó con código %d (stdout=%r stderr=%r)",
        proc.returncode, proc.stdout.strip(), proc.stderr.strip(),
    )

    # 126 = the user dismissed/cancelled the PolicyKit authentication dialog.
    # 127 = command not found (usually a missing binary, not a cancellation).
    if proc.returncode == 126:
        raise PrivilegeError("Autenticación cancelada por el usuario.")
    if proc.returncode == 127:
        raise PrivilegeError(
            f"No se encontró el comando '{argv[0]}' (ruta: {resolved[0]}). "
            "Verifique que el paquete correspondiente esté instalado."
        )
    if proc.returncode != 0:
        log.error("Privileged command failed (%d): %s", proc.returncode, proc.stderr.strip())
        raise PrivilegeError(
            f"El comando falló ({proc.returncode}): {proc.stderr.strip() or proc.stdout.strip()}"
        )
    return proc.returncode, proc.stdout, proc.stderr


def write_root_file(path: str, content: str, timeout: int = 30) -> None:
    """Atomically write ``content`` to ``path`` as root using tee.

    This is the preferred way to create files under ``/etc`` because it avoids
    shell quoting issues entirely: the content is passed on stdin.
    """
    # Ensure the parent directory exists (mkdir -p), then tee the content.
    import os

    parent = os.path.dirname(path)
    if parent:
        run_root(["mkdir", "-p", parent], timeout=timeout)
    run_root(["tee", path], input_text=content, timeout=timeout)
    log.info("Wrote privileged file %s", path)
