"""AgenteN8N — Workflows n8n importables, validador y ejecutor local de triaje de correos."""

from .email_triage import EmailTriageOutcome, build_daily_digest, classify_and_draft_email
from .n8n_validator import WorkflowAudit, validate_workflow_file, validate_workflows_dir
from .workflow_runner import DEFAULT_WORKFLOWS_DIR, N8NLocalRunner

__all__ = [
    "DEFAULT_WORKFLOWS_DIR",
    "EmailTriageOutcome",
    "N8NLocalRunner",
    "WorkflowAudit",
    "build_daily_digest",
    "classify_and_draft_email",
    "validate_workflow_file",
    "validate_workflows_dir",
]
