"""Single source of truth for the application's identity and paths.

Keeping the name, version and XDG directories in one place avoids scattering
literals across modules and makes future renames a one-file change.
"""
from __future__ import annotations

import os
import shutil
from pathlib import Path

# -- Identity ---------------------------------------------------------------
APP_NAME = "leonor"
APP_DISPLAY_NAME = "Leonor"
APP_SUBTITLE = "GNU/Linux Audio Optimizer"
APP_ID = "org.leonor.AudioOptimizer"
APP_VERSION = "1.0.0"

# Previous directory name, used only for a one-time config/data migration.
_LEGACY_NAME = "debian-pro-audio"


def _home() -> Path:
    return Path(os.environ.get("HOME") or Path.home())


def config_dir() -> Path:
    """Return the per-user configuration directory (XDG_CONFIG_HOME)."""
    base = os.environ.get("XDG_CONFIG_HOME")
    return (Path(base) if base else _home() / ".config") / APP_NAME


def data_dir() -> Path:
    """Return the per-user data/log directory (XDG_DATA_HOME)."""
    base = os.environ.get("XDG_DATA_HOME")
    return (Path(base) if base else _home() / ".local" / "share") / APP_NAME


def _migrate_legacy() -> None:
    """One-time copy of old 'debian-pro-audio' config/data into the new dirs.

    Best-effort: silently ignored on any error (e.g. read-only filesystem).
    """
    pairs = [
        (config_dir(), config_dir().parent / _LEGACY_NAME),
        (data_dir(), data_dir().parent / _LEGACY_NAME),
    ]
    for new, old in pairs:
        try:
            if not new.exists() and old.is_dir():
                shutil.copytree(old, new)
        except OSError:
            pass


_migrate_legacy()
