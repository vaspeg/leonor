"""Application configuration (user-local, JSON with 0600 permissions).

Holds user preferences such as the DeepSeek API key and a set of "dismissed"
diagnostic recommendations (so recurring informational hints can be hidden at
the user's request).
"""
from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any, Dict, Set

from .paths import APP_NAME, config_dir

log = logging.getLogger(f"{APP_NAME}.config")

CONFIG_DIR = config_dir()
CONFIG_FILE = CONFIG_DIR / "config.json"


class AppConfig:
    """Reads/writes the app's JSON config file atomically."""

    def __init__(self, path: Path = CONFIG_FILE) -> None:
        self.path = path
        self._data: Dict[str, Any] = {}
        self._load()

    def _load(self) -> None:
        try:
            if self.path.exists():
                self._data = json.loads(self.path.read_text("utf-8"))
        except (json.JSONDecodeError, OSError) as exc:
            log.warning("No se pudo leer la configuración (%s): %s", self.path, exc)
            self._data = {}

    def _save(self) -> None:
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(".tmp")
            tmp.write_text(json.dumps(self._data, indent=2, ensure_ascii=False), "utf-8")
            os.replace(tmp, self.path)
            try:
                self.path.chmod(0o600)
            except OSError:
                pass
        except OSError as exc:
            log.error("No se pudo guardar la configuración: %s", exc)

    # -- generic accessors -------------------------------------------------

    def get(self, key: str, default: Any = None) -> Any:
        return self._data.get(key, default)

    def set(self, key: str, value: Any) -> None:
        self._data[key] = value
        self._save()

    # -- dismissed checks --------------------------------------------------

    def dismissed_checks(self) -> Set[str]:
        return set(self._data.get("dismissed_checks", []))

    def dismiss_check(self, check_id: str) -> None:
        dismissed = self.dismissed_checks()
        dismissed.add(check_id)
        self._data["dismissed_checks"] = sorted(dismissed)
        self._save()

    def undismiss_check(self, check_id: str) -> None:
        dismissed = self.dismissed_checks()
        dismissed.discard(check_id)
        self._data["dismissed_checks"] = sorted(dismissed)
        self._save()

    # -- deepseek api key --------------------------------------------------

    def api_key(self) -> str:
        return self._data.get("deepseek_api_key", "") or ""

    def set_api_key(self, key: str) -> None:
        self._data["deepseek_api_key"] = key
        self._save()
