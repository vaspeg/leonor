"""Centralized logging and error-recording for the application.

Every critical operation is wrapped in try/except and logged here so that a
failure can be diagnosed, reported to the user, and (where applicable)
reverted.  The :class:`ChangeLog` class additionally persists an audit trail
of every system mutation so the user can review and manually undo actions.
"""
from __future__ import annotations

import json
import logging
import time
from typing import Any, Dict, List, Optional

from .paths import APP_NAME, data_dir

LOG_FORMAT = "%(asctime)s %(levelname)s [%(name)s] %(message)s"

# The application data directory (no root required) used for logs and state.
APP_DATA_DIR = data_dir()

LOG_DIR = APP_DATA_DIR / "logs"
LOG_FILE = LOG_DIR / "app.log"
CHANGELOG_FILE = APP_DATA_DIR / "changelog.json"


def ensure_dirs() -> bool:
    """Create the app data/log directories if they do not yet exist.

    Returns True on success.  Never raises: if the filesystem is read-only
    (containers, certain sandboxes), logging degrades gracefully to stderr.
    """
    try:
        LOG_DIR.mkdir(parents=True, exist_ok=True)
        return True
    except OSError:
        return False


def setup_logging(verbose: bool = False) -> logging.Logger:
    """Configure the root logger and return it.

    If the log directory cannot be created, falls back to stderr-only so the
    application still starts.
    """
    handlers = []
    if ensure_dirs():
        try:
            handlers.append(logging.FileHandler(LOG_FILE, encoding="utf-8"))
        except OSError:
            pass  # fall back to stderr only
    handlers.append(logging.StreamHandler())
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(level=level, format=LOG_FORMAT, handlers=handlers)
    return logging.getLogger(APP_NAME)


def get_logger(name: str = APP_NAME) -> logging.Logger:
    """Return a logger, ensuring base logging config exists.

    Unlike :func:`setup_logging`, this is safe to call at import time because
    it only configures (idempotently) via basicConfig if no handlers exist.
    """
    if not logging.getLogger().handlers and not logging.getLogger(APP_NAME).handlers:
        setup_logging()
    return logging.getLogger(name)


class ChangeLog:
    """Persistent, append-only audit trail of system mutations.

    Each entry records the action performed, the target (file, package, group,
    etc.), a backup of the original content (when reversible), and a
    human-readable description.  This is the backbone of the "reversibility"
    requirement: even if automatic rollback is not performed, the user (or a
    future version of the app) can restore the prior state.
    """

    def __init__(self) -> None:
        ensure_dirs()
        self._entries: List[Dict[str, Any]] = []
        self._load()

    def _load(self) -> None:
        if CHANGELOG_FILE.exists():
            try:
                self._entries = json.loads(CHANGELOG_FILE.read_text("utf-8"))
            except (json.JSONDecodeError, OSError) as exc:
                get_logger(f"{APP_NAME}.changelog").warning(
                    "Failed to read changelog: %s", exc
                )
                self._entries = []

    def _persist_ok(self) -> bool:
        """Return True if the changelog file is writable (best-effort)."""
        return ensure_dirs()

    def _save(self) -> None:
        if not self._persist_ok():
            get_logger(f"{APP_NAME}.changelog").warning(
                "Changelog no persistible (sistema de archivos de solo lectura)"
            )
            return
        try:
            CHANGELOG_FILE.write_text(
                json.dumps(self._entries, indent=2, ensure_ascii=False), "utf-8"
            )
        except OSError as exc:
            get_logger(f"{APP_NAME}.changelog").error(
                "Failed to persist changelog: %s", exc
            )

    def add(
        self,
        action: str,
        target: str,
        description: str,
        backup: Optional[str] = None,
        extra: Optional[Dict[str, Any]] = None,
    ) -> None:
        """Record a new change entry and persist it."""
        entry: Dict[str, Any] = {
            "timestamp": time.time(),
            "action": action,
            "target": target,
            "description": description,
            "backup": backup,
            "extra": extra or {},
        }
        self._entries.append(entry)
        self._save()

    def entries(self) -> List[Dict[str, Any]]:
        """Return a copy of all recorded changes, newest first."""
        return list(reversed(self._entries))

    def clear(self) -> None:
        """Erase the audit trail (used after a successful full revert)."""
        self._entries = []
        self._save()
