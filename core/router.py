"""PipeWire routing (patchbay) backend.

This module discovers PipeWire nodes and ports and performs connect/disconnect
operations.  It also persists "scenes" (named sets of connections) so users can
save and restore recurring signal flows.

Two discovery backends are supported:
- ``pactl`` (PulseAudio-compatible CLI) is widely available and easy to parse.
- ``pw-cli`` / ``pw-dump`` (native PipeWire) gives the richest, most accurate
  node/port graph and is preferred when present.

We use ``pw-cli`` first and fall back to ``pactl``.  Both are read-only for
listing; ``pw-link`` performs connections directly against the PipeWire
session without root.
"""
from __future__ import annotations

import json
import logging
import os
import shutil
import subprocess
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from .paths import config_dir

log = logging.getLogger("leonor.router")

SCENES_DIR = config_dir() / "scenes"


@dataclass
class Port:
    """A single input/output port of a PipeWire node."""

    node_id: str
    node_name: str
    port_id: str
    port_name: str
    direction: str  # "in" or "out"
    category: str

    @property
    def full_name(self) -> str:
        """The ``node:port`` name understood by ``pw-link``."""
        if ":" in self.port_name and self.port_name.startswith(self.node_name):
            return self.port_name
        return f"{self.node_name}:{self.port_name}"


@dataclass
class Node:
    """A PipeWire node (source or sink), grouping its ports."""

    node_id: str
    name: str
    description: str
    category: str
    ports: List[Port] = field(default_factory=list)


class PipeWireRouter:
    """Discovers and manipulates the PipeWire routing graph."""

    # -- discovery ---------------------------------------------------------

    def list_nodes(self) -> List[Node]:
        """Return the list of nodes (and their ports) via the best backend."""
        # Propagate XDG_RUNTIME_DIR if it was unset (e.g. launched from a menu)
        # so pw-dump/pw-link can reach the user's PipeWire socket.
        self._ensure_runtime_dir()

        if shutil.which("pw-dump"):
            try:
                return self._nodes_from_pwdump()
            except Exception as exc:  # noqa: BLE001
                log.warning("pw-dump falló, usando pactl: %s", exc)
        if shutil.which("pactl"):
            try:
                return self._nodes_from_pactl()
            except (OSError, subprocess.SubprocessError) as exc:
                log.warning("pactl falló: %s", exc)
        return []

    @staticmethod
    def _ensure_runtime_dir() -> None:
        """Set XDG_RUNTIME_DIR if missing, so PipeWire CLIs can connect."""
        if os.environ.get("XDG_RUNTIME_DIR"):
            return
        # Default to /run/user/<uid> (created by systemd-logind).
        uid = os.getuid()
        candidate = f"/run/user/{uid}"
        if os.path.isdir(candidate):
            os.environ["XDG_RUNTIME_DIR"] = candidate

    def _nodes_from_pwdump(self) -> List[Node]:
        """Parse ``pw-dump`` JSON for nodes and ports."""
        out = subprocess.run(
            ["pw-dump"], capture_output=True, text=True, timeout=15
        )
        if out.returncode != 0:
            raise RuntimeError(f"pw-dump exit {out.returncode}: {out.stderr.strip()}")
        data = json.loads(out.stdout)

        nodes: Dict[str, Node] = {}
        ports: List[Port] = []

        for obj in data:
            obj_type = obj.get("type", "")
            info = obj.get("info", {}) or {}
            props = info.get("props", {}) or {}

            if obj_type == "PipeWire:Interface:Node":
                # The object id lives at the TOP level (obj["id"]), not inside
                # info (info has only props/params/state).  Fall back to
                # info["id"] for older pw-dump versions that put it there.
                node_id = str(obj.get("id", info.get("id", "")))
                cat = self._categorize(props)
                nodes[node_id] = Node(
                    node_id=node_id,
                    name=props.get("node.name", props.get("node.description", "?")),
                    description=props.get("node.description", props.get("node.name", "?")),
                    category=cat,
                    ports=[],
                )
            elif obj_type == "PipeWire:Interface:Port":
                # node.id in props is an int referencing the parent node's id;
                # normalize to str so it matches the node dict key above.
                node_id = str(props.get("node.id", ""))
                direction = info.get("direction", props.get("port.direction", "out"))
                if str(direction).lower() in ("input", "in", "0"):
                    direction = "in"
                else:
                    direction = "out"
                # Port id is also at the top level.
                port_id = str(obj.get("id", info.get("id", "")))
                ports.append(Port(
                    node_id=node_id,
                    node_name="",  # filled in below from the parent node
                    port_id=port_id,
                    port_name=props.get("port.name", "?"),
                    direction=direction,
                    category="?",
                ))

        # Second pass: attach each port to its parent node and copy the node's
        # name/category.  (The port's own props do NOT contain node.name -- only
        # node.id -- so this lookup by id is essential; otherwise full_name was
        # "?:<port>" which pw-link rejects.)
        for p in ports:
            node = nodes.get(p.node_id)
            if node is not None:
                p.node_name = node.name
                p.category = node.category
                node.ports.append(p)

        return list(nodes.values())

    def _nodes_from_pactl(self) -> List[Node]:
        """Parse ``pactl list short`` output into nodes/ports.

        The short format yields ``source``/``sink`` lines we group into nodes.
        """
        nodes: List[Node] = []
        sinks = subprocess.run(
            ["pactl", "list", "short", "sinks"], capture_output=True, text=True, timeout=10
        ).stdout.splitlines()
        sources = subprocess.run(
            ["pactl", "list", "short", "sources"], capture_output=True, text=True, timeout=10
        ).stdout.splitlines()

        idx = 0
        for line in sinks:
            parts = line.split("\t")
            if len(parts) >= 2:
                name = parts[1]
                nodes.append(Node(
                    node_id=f"sink-{idx}", name=name, description=parts[-1] or name,
                    category="Hardware" if "alsa" in name else "Aplicaciones",
                    ports=[Port(f"sink-{idx}", name, f"sink-{idx}-in", name, "in",
                                "Hardware")],
                ))
                idx += 1
        for line in sources:
            parts = line.split("\t")
            if len(parts) >= 2:
                name = parts[1]
                nodes.append(Node(
                    node_id=f"src-{idx}", name=name, description=parts[-1] or name,
                    category="Hardware" if "alsa" in name else "Aplicaciones",
                    ports=[Port(f"src-{idx}", name, f"src-{idx}-out", name, "out",
                                "Hardware")],
                ))
                idx += 1
        return nodes

    @staticmethod
    def _categorize(props: Dict) -> str:
        """Group a node into "Hardware", "Aplicaciones" or "Virtuales".

        Heuristics (best-effort, portable across PipeWire versions and any
        vendor's device names):
          * Hardware: ALSA-backed devices (``device.api`` present, or node name /
            object path containing 'alsa', or media.class Audio/Device).
          * Virtuales: monitor ports and internal/driver nodes.
          * Aplicaciones: everything else (streams, apps, etc.).
        """
        media_class = props.get("media.class", "")
        name = props.get("node.name", "").lower()
        obj_path = props.get("object.path", "").lower()

        is_alsa = bool(props.get("device.api")) or "alsa" in name or "alsa" in obj_path
        is_device_class = media_class.startswith("Audio/Device")
        if is_alsa or is_device_class:
            return "Hardware"
        if "monitor" in name or media_class.endswith("/Internal"):
            return "Virtuales"
        return "Aplicaciones"

    # -- connections -------------------------------------------------------

    def list_links(self) -> List[Tuple[str, str]]:
        """Return existing connections as (out_port, in_port) names via pw-link.

        ``pw-link -l`` prints the graph as *pairs of lines*::

            <port A>
              |-> <port B>      # A is an OUTPUT feeding B (input)
            <port C>
              |<- <port D>      # D is an OUTPUT feeding C (input)

        So the first line is one endpoint and the arrow line holds the other; we
        must buffer the previous port line to reconstruct each (out, in) pair.
        Some pw-link versions put both on one line, which we also handle.
        """
        if not shutil.which("pw-link"):
            return []
        try:
            out = subprocess.run(["pw-link", "-l"], capture_output=True, text=True, timeout=10)
        except (OSError, subprocess.SubprocessError):
            return []

        links: List[Tuple[str, str]] = []
        pending: Optional[str] = None
        for raw in out.stdout.splitlines():
            stripped = raw.strip()
            if not stripped:
                continue

            if stripped.startswith("|->"):
                target = stripped[3:].strip()
                if pending and target:
                    links.append((pending, target))  # pending=output, target=input
                pending = None
            elif stripped.startswith("|<-"):
                source = stripped[3:].strip()
                if pending and source:
                    links.append((source, pending))  # source=output, pending=input
                pending = None
            elif "|->" in stripped:
                a, b = stripped.split("|->", 1)
                if a.strip() and b.strip():
                    links.append((a.strip(), b.strip()))
                pending = None
            elif "|<-" in stripped:
                a, b = stripped.split("|<-", 1)
                if a.strip() and b.strip():
                    links.append((b.strip(), a.strip()))
                pending = None
            else:
                pending = stripped
        return links

    def connect(self, out_port: str, in_port: str) -> Tuple[bool, str]:
        """Connect an output port to an input port.

        Returns ``(ok, message)`` so the UI can show the real error.
        """
        return self._pw_link(out_port, in_port)

    def disconnect(self, out_port: str, in_port: str) -> Tuple[bool, str]:
        """Disconnect two linked ports. Returns ``(ok, message)``."""
        return self._pw_link("-d", out_port, in_port)

    @staticmethod
    def _pw_link(*args: str) -> Tuple[bool, str]:
        pw_link = shutil.which("pw-link")
        if not pw_link:
            return (False, "pw-link no está disponible; instale pipewire-bin.")
        try:
            proc = subprocess.run([pw_link, *args], capture_output=True, text=True, timeout=10)
            if proc.returncode == 0:
                return (True, "")
            detail = (proc.stderr or proc.stdout or "error desconocido").strip()
            log.error("pw-link %s falló: %s", " ".join(args), detail)
            return (False, detail)
        except (OSError, subprocess.TimeoutExpired) as exc:
            log.error("pw-link falló: %s", exc)
            return (False, str(exc))

    # -- scenes ------------------------------------------------------------

    def save_scene(self, name: str) -> List[Tuple[str, str]]:
        """Snapshot the current link set under a name and return it."""
        links = self.list_links()
        SCENES_DIR.mkdir(parents=True, exist_ok=True)
        self._scene_path(name).write_text(
            json.dumps(links, indent=2), "utf-8"
        )
        log.info("Escena guardada: %s (%d conexiones)", name, len(links))
        return links

    def load_scene(self, name: str) -> List[Tuple[str, str]]:
        """Load a saved scene and return its link list."""
        path = self._scene_path(name)
        if not path.exists():
            raise FileNotFoundError(f"Escena no encontrada: {name}")
        return json.loads(path.read_text("utf-8"))

    def apply_scene(self, name: str) -> Dict:
        """Restore a scene: disconnect current links, then (re)connect saved ones."""
        links = self.load_scene(name)
        # Best-effort: first break every existing link.
        for out, inp in self.list_links():
            self.disconnect(out, inp)
        applied = 0
        failed: List[Tuple[str, str]] = []
        for out, inp in links:
            ok, _msg = self.connect(out, inp)
            if ok:
                applied += 1
            else:
                failed.append((out, inp))
        log.info("Escena %s aplicada: %d OK, %d fallos", name, applied, len(failed))
        return {"applied": applied, "failed": failed}

    def list_scenes(self) -> List[str]:
        if not SCENES_DIR.exists():
            return []
        return sorted(p.stem for p in SCENES_DIR.glob("*.json"))

    @staticmethod
    def _scene_path(name: str) -> Path:
        safe = "".join(c if c.isalnum() or c in "-_ " else "_" for c in name)
        return SCENES_DIR / f"{safe}.json"
