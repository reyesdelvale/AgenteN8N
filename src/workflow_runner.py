"""Ejecutor local paso a paso del workflow n8n de triaje de correos y bandeja."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from .email_triage import EmailTriageOutcome, build_daily_digest, classify_and_draft_email

DEFAULT_WORKFLOWS_DIR = Path(__file__).resolve().parent.parent / "workflows"


class N8NLocalRunner:
    """Ejecuta localmente la ruta de nodos de 01_triaje_correos_webhook.json y mantiene bitácora."""

    def __init__(self, workflows_dir: Path | str = DEFAULT_WORKFLOWS_DIR) -> None:
        self.workflows_dir = Path(workflows_dir)
        triage_path = self.workflows_dir / "01_triaje_correos_webhook.json"
        self._workflow = json.loads(triage_path.read_text(encoding="utf-8"))
        self._nodes_by_name = {node["name"]: node for node in self._workflow["nodes"]}
        self.history: list[EmailTriageOutcome] = []

    def _trace_step(self, step: int, node_name: str, started: float, detail: str) -> dict[str, Any]:
        node = self._nodes_by_name.get(node_name, {})
        return {
            "step": step,
            "node_id": node.get("id", f"step-{step}"),
            "node_name": node_name,
            "node_type": node.get("type", "n8n-nodes-base.code"),
            "duration_ms": round((time.perf_counter() - started) * 1000, 3),
            "detail": detail,
        }

    def run_email_webhook(
        self,
        *,
        sender: str,
        subject: str,
        body: str,
        email_id: str | None = None,
    ) -> EmailTriageOutcome:
        if not (subject or "").strip() and not (body or "").strip():
            raise ValueError("El correo debe incluir al menos asunto o cuerpo.")

        assigned_id = (email_id or f"MAIL-{len(self.history) + 1:02d}").strip()[:64]
        trace: list[dict[str, Any]] = []

        t0 = time.perf_counter()
        trace.append(self._trace_step(1, "Webhook Correo Entrante", t0, f"Recibido evento {assigned_id} desde {sender or 'desconocido'}"))

        t1 = time.perf_counter()
        result = classify_and_draft_email(email_id=assigned_id, sender=sender, subject=subject, body=body)
        pii_note = f"PII enmascarado: {', '.join(result['pii_redacted'])}" if result["pii_redacted"] else "Sin PII sensible en cuerpo"
        trace.append(self._trace_step(2, "Guardrail Validar y Proteger PII", t1, pii_note))

        t2 = time.perf_counter()
        trace.append(
            self._trace_step(
                3,
                "Clasificar Intencion Urgencia y Plazo",
                t2,
                f"Categoría={result['category']} | Prioridad={result['priority']} | Plazo={result['due_hint']}",
            )
        )

        t3 = time.perf_counter()
        trace.append(
            self._trace_step(
                4,
                "Switch Enrutar por Categoria",
                t3,
                f"Rama seleccionada -> '{result['category']}' ({result['target_node']})",
            )
        )

        t4 = time.perf_counter()
        action_note = f"Cola: {result['queue']} | Tarea creada: {'sí' if result['task_created'] else 'no (cuarentena)'}"
        trace.append(self._trace_step(5, result["target_node"], t4, action_note))

        t5 = time.perf_counter()
        trace.append(self._trace_step(6, "Responder Webhook con Traza", t5, "HTTP 200 JSON retornado al emisor"))

        outcome = EmailTriageOutcome(
            email_id=result["email_id"],
            sender=result["sender"],
            subject=result["subject"],
            redacted_body=result["redacted_body"],
            pii_redacted=result["pii_redacted"],
            category=result["category"],
            priority=result["priority"],
            due_hint=result["due_hint"],
            queue=result["queue"],
            action_summary=result["action_summary"],
            task_created=result["task_created"],
            reply_draft=result["reply_draft"],
            workflow_trace=trace,
        )
        self.history.append(outcome)
        return outcome

    def get_digest(self) -> dict[str, Any]:
        return build_daily_digest(self.history)

    def reset_history(self) -> None:
        self.history.clear()
