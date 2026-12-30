"""Motor de triaje inteligente de correos, extracción de tareas y resumen diario."""

from __future__ import annotations

import re
import unicodedata
from collections import Counter
from dataclasses import asdict, dataclass, field
from typing import Any

MAX_BODY_CHARS = 3000

PII_PATTERNS: tuple[tuple[str, re.Pattern[str], str], ...] = (
    ("tarjeta", re.compile(r"\b(?:\d[ -]*?){13,16}\b"), "[TARJETA_REDACTADA]"),
    ("rut_dni", re.compile(r"\b\d{1,2}\.?\d{3}\.?\d{3}-[0-9Kk]\b"), "[RUT_REDACTADO]"),
)

SPAM_PATTERNS = (
    "loteria", "premio", "cripto gratis", "haz clic aqui", "herencia",
    "bitcoin gratis", "ganaste", "reclamar tu herencia", "oferta millonaria",
)

CATEGORY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "ventas": ("cotizacion", "presupuesto", "demo", "comprar", "propuesta", "licencias", "precio", "comercial"),
    "soporte": ("error", "500", "caido", "falla", "no funciona", "incidente", "bug", "acceso", "portal", "exportar"),
    "facturacion": ("factura", "pago", "cobro", "reembolso", "boleta", "duplicada", "nota de credito", "transferencia"),
}

HIGH_PRIORITY_TERMS = ("urgente", "critico", "hoy mismo", "bloqueado", "caido", "error 500", "inmediato")
DUE_PATTERNS: tuple[tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"\b(hoy mismo|hoy)\b"), "Hoy (SLA 4h)"),
    (re.compile(r"\b(manana)\b"), "Mañana (SLA 24h)"),
    (re.compile(r"\b(antes del (?:lunes|martes|miercoles|jueves|viernes))\b"), ""),
    (re.compile(r"\b(para el \d{1,2}/\d{1,2}(?:/\d{2,4})?)\b"), ""),
    (re.compile(r"\b(en \d+ horas?)\b"), ""),
)

CATEGORY_ROUTES: dict[str, dict[str, str]] = {
    "ventas": {
        "node_name": "Crear Oportunidad y Borrador Ventas",
        "queue": "Equipo Comercial",
        "default_action": "Enviar cotización/propuesta comercial y coordinar demostración.",
    },
    "soporte": {
        "node_name": "Crear Ticket y Borrador Soporte",
        "queue": "Mesa de Soporte Técnico",
        "default_action": "Diagnosticar incidente reportado y confirmar solución al usuario.",
    },
    "facturacion": {
        "node_name": "Crear Tarea Facturacion",
        "queue": "Administración y Finanzas",
        "default_action": "Revisar comprobante/factura y gestionar regularización o reembolso.",
    },
    "spam": {
        "node_name": "Cuarentena Spam Sin Respuesta",
        "queue": "Cuarentena / Filtro Anti-Spam",
        "default_action": "Archivar automáticamente en cuarentena sin enviar respuesta.",
    },
}


def normalize_text(text: str) -> str:
    decomposed = unicodedata.normalize("NFKD", text.lower())
    without_accents = "".join(ch for ch in decomposed if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", without_accents).strip()


def redact_sensitive_fields(text: str) -> tuple[str, list[str]]:
    redacted = text
    detected: list[str] = []
    for label, pattern, replacement in PII_PATTERNS:
        if pattern.search(redacted):
            detected.append(label)
            redacted = pattern.sub(replacement, redacted)
    return redacted, detected


def extract_due_hint(normalized: str) -> str:
    for pattern, fixed_label in DUE_PATTERNS:
        match = pattern.search(normalized)
        if match:
            return fixed_label or match.group(1).capitalize()
    return "Sin fecha explícita (SLA estándar 48h)"


@dataclass(frozen=True)
class EmailTriageOutcome:
    email_id: str
    sender: str
    subject: str
    redacted_body: str
    pii_redacted: list[str]
    category: str
    priority: str
    due_hint: str
    queue: str
    action_summary: str
    task_created: bool
    reply_draft: str
    workflow_trace: list[dict[str, Any]] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def classify_and_draft_email(
    *,
    email_id: str,
    sender: str,
    subject: str,
    body: str,
) -> dict[str, Any]:
    """Ejecuta la lógica real de clasificación, extracción de plazo/tarea y borrador."""
    bounded_body = (body or "").strip()[:MAX_BODY_CHARS]
    clean_subject = (subject or "(Sin asunto)").strip()[:160]
    clean_sender = (sender or "desconocido@example.com").strip()[:120]

    redacted_body, pii_found = redact_sensitive_fields(bounded_body)
    combined_norm = normalize_text(f"{clean_subject} {redacted_body}")

    # 1. Filtro anti-spam primero
    if any(pat in combined_norm for pat in SPAM_PATTERNS):
        category = "spam"
        priority = "baja"
    else:
        scores = {
            cat: sum(1 for kw in kws if kw in combined_norm)
            for cat, kws in CATEGORY_KEYWORDS.items()
        }
        best_cat, best_hits = max(scores.items(), key=lambda item: item[1])
        category = best_cat if best_hits > 0 else "soporte"

        if any(term in combined_norm for term in HIGH_PRIORITY_TERMS):
            priority = "alta"
        elif category in {"ventas", "facturacion"}:
            priority = "media"
        else:
            priority = "media"

    route = CATEGORY_ROUTES[category]
    due_hint = "No aplica (cuarentena)" if category == "spam" else extract_due_hint(combined_norm)
    task_created = category != "spam"

    if category == "ventas":
        reply_draft = (
            f"Hola,\n\nGracias por contactarnos respecto a \"{clean_subject}\". "
            f"Derivamos tu solicitud a nuestro {route['queue']} para preparar la propuesta y coordinar una demo "
            f"(compromiso objetivo: {due_hint}).\n\nSaludos,\nEquipo Comercial"
        )
    elif category == "soporte":
        reply_draft = (
            f"Hola,\n\nRecibimos tu reporte sobre \"{clean_subject}\" con prioridad {priority.upper()}. "
            f"Nuestro equipo de {route['queue']} ya abrió el caso ({email_id}) para diagnóstico y te actualizaremos a la brevedad "
            f"(referencia de atención: {due_hint}).\n\nSaludos,\nMesa de Soporte"
        )
    elif category == "facturacion":
        reply_draft = (
            f"Hola,\n\nHemos recibido tu consulta de facturación \"{clean_subject}\" (caso {email_id}). "
            f"{route['queue']} validará el registro y te informará la resolución estimada ({due_hint}).\n\nSaludos,\nAdministración y Finanzas"
        )
    else:
        reply_draft = "(Sin respuesta automática: mensaje clasificado como SPAM y enviado a cuarentena.)"

    return {
        "email_id": email_id,
        "sender": clean_sender,
        "subject": clean_subject,
        "redacted_body": redacted_body,
        "pii_redacted": pii_found,
        "category": category,
        "priority": priority,
        "due_hint": due_hint,
        "queue": route["queue"],
        "target_node": route["node_name"],
        "action_summary": f"{route['default_action']} [{clean_subject}]",
        "task_created": task_created,
        "reply_draft": reply_draft,
    }


def build_daily_digest(outcomes: list[EmailTriageOutcome]) -> dict[str, Any]:
    """Ejecuta el consolidado del Workflow 03 (Resumen Diario de Bandeja)."""
    total = len(outcomes)
    by_category = Counter(o.category for o in outcomes)
    tasks = [o for o in outcomes if o.task_created]
    high_priority_tasks = [t for t in tasks if t.priority == "alta"]

    kpis = {
        "total_emails": total,
        "tasks_created": len(tasks),
        "high_priority_tasks": len(high_priority_tasks),
        "spam_quarantined": by_category.get("spam", 0),
        "by_category": {
            "ventas": by_category.get("ventas", 0),
            "soporte": by_category.get("soporte", 0),
            "facturacion": by_category.get("facturacion", 0),
            "spam": by_category.get("spam", 0),
        },
    }

    lines = [
        "# Resumen Diario de Bandeja y Tareas (Workflow n8n 03)",
        "",
        "## Indicadores del Día",
        f"- **Correos procesados:** {kpis['total_emails']}",
        f"- **Tareas accionables creadas:** {kpis['tasks_created']}",
        f"- **Tareas de prioridad ALTA (alerta SLA):** {kpis['high_priority_tasks']}",
        f"- **Mensajes en cuarentena (Spam):** {kpis['spam_quarantined']}",
        "",
        "## Distribución por Categoría",
        f"- Ventas: {kpis['by_category']['ventas']}",
        f"- Soporte: {kpis['by_category']['soporte']}",
        f"- Facturación: {kpis['by_category']['facturacion']}",
        f"- Spam: {kpis['by_category']['spam']}",
        "",
        "## Tareas Pendientes Priorizadas",
    ]

    if tasks:
        ordered = sorted(tasks, key=lambda item: (0 if item.priority == "alta" else 1, item.email_id))
        for item in ordered:
            lines.append(
                f"- **[{item.priority.upper()}] `{item.email_id}` ({item.queue})** — {item.subject} | Plazo: *{item.due_hint}*"
            )
    else:
        lines.append("- Sin tareas pendientes en la bandeja actual.")

    return {
        "kpis": kpis,
        "sla_alert_triggered": kpis["high_priority_tasks"] > 0,
        "pending_tasks": [
            {
                "email_id": t.email_id,
                "category": t.category,
                "priority": t.priority,
                "queue": t.queue,
                "due_hint": t.due_hint,
                "subject": t.subject,
                "action_summary": t.action_summary,
            }
            for t in tasks
        ],
        "digest_markdown": "\n".join(lines),
    }
