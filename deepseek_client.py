"""DeepSeek API integration.

DeepSeek exposes an OpenAI-compatible chat endpoint, so we use the official
``openai`` Python library with ``base_url`` pointed at ``https://api.deepseek.com``
and the ``deepseek-chat`` model.

All calls are *asynchronous* (via ``openai.AsyncOpenAI``) so the GTK main loop
is never blocked.  The user's API key is stored only in the local config file
(never logged), and is optionally supplied as the ``DEEPSEEK_API_KEY``
environment variable.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
from typing import Any, Dict, Optional

from core.config import AppConfig

log = logging.getLogger("leonor.deepseek")

BASE_URL = "https://api.deepseek.com"
MODEL = os.environ.get("DEEPSEEK_MODEL", "deepseek-chat")

# The import is optional: the module remains importable (and the rest of the
# app functional) even if the openai package is not yet installed.
try:
    from openai import AsyncOpenAI  # type: ignore[import-untyped]
    OPENAI_AVAILABLE = True
except ImportError:  # pragma: no cover
    OPENAI_AVAILABLE = False
    AsyncOpenAI = None  # type: ignore[assignment]


class DeepSeekClient:
    """Async client for the DeepSeek chat API."""

    def __init__(self, api_key: Optional[str] = None, base_url: str = BASE_URL, model: str = MODEL) -> None:
        self.api_key = api_key or self._load_api_key()
        self.base_url = base_url
        self.model = model

    # -- config ------------------------------------------------------------

    @staticmethod
    def _load_api_key() -> Optional[str]:
        """Load the stored API key from env or the local config file."""
        env = os.environ.get("DEEPSEEK_API_KEY")
        if env:
            return env
        key = AppConfig().api_key()
        return key or None

    @staticmethod
    def save_api_key(api_key: str) -> None:
        """Persist the API key to the local config file (mode 0600)."""
        AppConfig().set_api_key(api_key)
        log.info("Clave API DeepSeek guardada (no registrada)")

    @staticmethod
    def is_configured() -> bool:
        return DeepSeekClient._load_api_key() is not None

    # -- async chat --------------------------------------------------------

    def _client(self) -> Any:
        if not OPENAI_AVAILABLE:
            raise RuntimeError(
                "La biblioteca 'openai' no está instalada. "
                "Instálela con: sudo apt install python3-openai"
            )
        # Re-read the key on every call so a key added in Preferencias is
        # picked up by windows that were already open.
        api_key = self.api_key or self._load_api_key()
        if not api_key:
            raise ValueError("No hay clave API de DeepSeek configurada.")
        return AsyncOpenAI(api_key=api_key, base_url=self.base_url)

    async def chat(self, system_prompt: str, user_prompt: str) -> str:
        """Send a single-turn chat completion and return the text response."""
        client = self._client()
        resp = await client.chat.completions.create(
            model=self.model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            temperature=0.3,
            stream=False,
        )
        return resp.choices[0].message.content or ""

    # -- use cases ---------------------------------------------------------

    async def diagnose(self, system_state: Dict) -> str:
        """Explain why the system is red and how to fix it."""
        system_prompt = (
            "Eres un ingeniero de audio en Linux (PipeWire/JACK/ALSA). "
            "Recibes un resumen JSON del estado de un sistema GNU/Linux y debes "
            "explicar en español, de forma clara, por qué no está optimizado "
            "para audio en tiempo real y dar pasos concretos para solucionarlo."
        )
        user_prompt = "Estado del sistema:\n" + json.dumps(system_state, indent=2, ensure_ascii=False)
        return await self.chat(system_prompt, user_prompt)

    async def recommend_tuning(self, hardware: Dict, use_case: str) -> str:
        """Recommend sample rate and buffer size for given hardware/use case."""
        system_prompt = (
            "Eres un experto en latencia de audio en PipeWire. A partir del "
            "hardware (CPU, interfaz) y el uso previsto, recomienda valores de "
            "sample rate y buffer size/quantum, explicando el razonamiento."
        )
        user_prompt = f"Hardware: {json.dumps(hardware, ensure_ascii=False)}\nUso: {use_case}"
        return await self.chat(system_prompt, user_prompt)

    async def suggest_routing(self, nodes: Dict, user_request: str) -> str:
        """Suggest PipeWire connections for a described signal flow."""
        system_prompt = (
            "Eres un asistente de ruteo de PipeWire. Dada la lista de nodos y "
            "puertos disponibles y una petición en lenguaje natural, sugiere la "
            "lista exacta de conexiones (puerto de salida -> puerto de entrada) "
            "a crear. Responde en español de forma concisa."
        )
        user_prompt = f"Nodos: {json.dumps(nodes, ensure_ascii=False)}\nPetición: {user_request}"
        return await self.chat(system_prompt, user_prompt)

    # -- sync helpers for GLib integration ---------------------------------

    def diagnose_sync(self, system_state: Dict) -> str:
        """Synchronous wrapper used by the UI's GLib idle handlers."""
        return asyncio.run(self.diagnose(system_state))

    def suggest_routing_sync(self, nodes: Dict, user_request: str) -> str:
        return asyncio.run(self.suggest_routing(nodes, user_request))

    def recommend_tuning_sync(self, hardware: Dict, use_case: str) -> str:
        return asyncio.run(self.recommend_tuning(hardware, use_case))
