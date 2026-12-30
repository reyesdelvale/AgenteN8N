"""Validador estructural y de seguridad para workflows JSON de n8n."""

from __future__ import annotations

import json
import re
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

TRIGGER_TYPES = frozenset(
    {
        "n8n-nodes-base.webhook",
        "n8n-nodes-base.scheduleTrigger",
        "n8n-nodes-base.emailReadImap",
        "n8n-nodes-base.manualTrigger",
    }
)

HARDCODED_SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("openai_key", re.compile(r"sk-[A-Za-z0-9]{16,}")),
    ("github_token", re.compile(r"ghp_[A-Za-z0-9]{20,}")),
    ("aws_key", re.compile(r"AKIA[0-9A-Z]{16}")),
    ("bearer_literal", re.compile(r"Bearer\s+[A-Za-z0-9._-]{20,}")),
)


@dataclass(frozen=True)
class WorkflowAudit:
    filename: str
    name: str
    valid: bool
    node_count: int
    connection_count: int
    triggers: list[str]
    errors: list[str]
    security_warnings: list[str]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def validate_n8n_workflow_data(data: dict[str, Any], filename: str = "workflow.json") -> WorkflowAudit:
    """Audita estructura, conexiones y ausencia de secretos en un workflow n8n."""
    errors: list[str] = []
    security_warnings: list[str] = []

    name = str(data.get("name") or "").strip()
    if not name:
        errors.append("Falta el campo 'name' del workflow.")

    nodes = data.get("nodes")
    connections = data.get("connections")

    if not isinstance(nodes, list) or not nodes:
        errors.append("El workflow debe contener una lista no vacía de 'nodes'.")
        nodes = []
    if not isinstance(connections, dict):
        errors.append("El workflow debe contener un objeto 'connections'.")
        connections = {}

    seen_ids: set[str] = set()
    seen_names: set[str] = set()
    triggers: list[str] = []

    for idx, node in enumerate(nodes, start=1):
        if not isinstance(node, dict):
            errors.append(f"El nodo #{idx} debe ser un objeto.")
            continue
        nid = str(node.get("id") or "").strip()
        nname = str(node.get("name") or "").strip()
        ntype = str(node.get("type") or "").strip()

        if not nid or not nname or not ntype:
            errors.append(f"El nodo #{idx} requiere 'id', 'name' y 'type'.")
            continue
        if nid in seen_ids:
            errors.append(f"ID de nodo duplicado: '{nid}'.")
        if nname in seen_names:
            errors.append(f"Nombre de nodo duplicado: '{nname}'.")
        seen_ids.add(nid)
        seen_names.add(nname)

        if ntype in TRIGGER_TYPES or ntype.lower().endswith("trigger"):
            triggers.append(f"{nname} ({ntype})")

    if not triggers:
        errors.append("El workflow no declara ningún nodo Trigger (Webhook, Schedule, etc.).")

    connection_count = 0
    for src_name, outputs in connections.items():
        if src_name not in seen_names:
            errors.append(f"Conexión desde nodo inexistente: '{src_name}'.")
            continue
        main_branches = outputs.get("main", []) if isinstance(outputs, dict) else []
        for branch in main_branches:
            if not isinstance(branch, list):
                continue
            for edge in branch:
                target = edge.get("node") if isinstance(edge, dict) else None
                connection_count += 1
                if target not in seen_names:
                    errors.append(f"Conexión desde '{src_name}' apunta a nodo inexistente: '{target}'.")

    serialized = json.dumps(data, ensure_ascii=False)
    for label, pattern in HARDCODED_SECRET_PATTERNS:
        if pattern.search(serialized):
            security_warnings.append(f"Posible secreto embebido ({label}).")

    return WorkflowAudit(
        filename=filename,
        name=name or filename,
        valid=(not errors and not security_warnings),
        node_count=len(nodes),
        connection_count=connection_count,
        triggers=triggers,
        errors=errors,
        security_warnings=security_warnings,
    )


def validate_workflow_file(path: Path | str) -> WorkflowAudit:
    file_path = Path(path)
    try:
        data = json.loads(file_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return WorkflowAudit(
            filename=file_path.name,
            name=file_path.name,
            valid=False,
            node_count=0,
            connection_count=0,
            triggers=[],
            errors=[f"No se pudo leer/parsear JSON: {exc}"],
            security_warnings=[],
        )
    if not isinstance(data, dict):
        return WorkflowAudit(
            filename=file_path.name,
            name=file_path.name,
            valid=False,
            node_count=0,
            connection_count=0,
            triggers=[],
            errors=["El archivo JSON raíz debe ser un objeto de workflow n8n."],
            security_warnings=[],
        )
    return validate_n8n_workflow_data(data, filename=file_path.name)


def validate_workflows_dir(directory: Path | str) -> list[WorkflowAudit]:
    dir_path = Path(directory)
    if not dir_path.is_dir():
        return []
    return [validate_workflow_file(p) for p in sorted(dir_path.glob("*.json"))]
