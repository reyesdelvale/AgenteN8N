"""Pruebas del validador de workflows n8n, triaje de correos y resumen diario."""

from __future__ import annotations

import unittest

from src.n8n_validator import validate_n8n_workflow_data, validate_workflows_dir
from src.workflow_runner import DEFAULT_WORKFLOWS_DIR, N8NLocalRunner


class TestN8NValidator(unittest.TestCase):
    def test_all_repository_workflows_are_valid_and_secret_free(self) -> None:
        audits = validate_workflows_dir(DEFAULT_WORKFLOWS_DIR)
        self.assertEqual(len(audits), 3)
        for audit in audits:
            self.assertTrue(audit.valid, f"Workflow inválido {audit.filename}: {audit.errors} {audit.security_warnings}")
            self.assertGreaterEqual(audit.node_count, 3)
            self.assertTrue(audit.triggers)

    def test_validator_catches_broken_connection_and_hardcoded_secret(self) -> None:
        bad = {
            "name": "Broken",
            "nodes": [
                {"id": "1", "name": "Start", "type": "n8n-nodes-base.webhook", "parameters": {"token": "sk-1234567890abcdef1234"}}
            ],
            "connections": {"Start": {"main": [[{"node": "MissingNode", "type": "main", "index": 0}]]}},
        }
        audit = validate_n8n_workflow_data(bad, "bad.json")
        self.assertFalse(audit.valid)
        self.assertTrue(audit.errors)
        self.assertTrue(audit.security_warnings)


class TestEmailTriageWorkflow(unittest.TestCase):
    def test_routes_sales_support_billing_and_spam_correctly(self) -> None:
        runner = N8NLocalRunner()

        sales = runner.run_email_webhook(
            email_id="M1",
            sender="lead@cliente.cl",
            subject="Solicitud urgente de cotización",
            body="Necesitamos propuesta y demo antes del viernes.",
        )
        self.assertEqual(sales.category, "ventas")
        self.assertEqual(sales.priority, "alta")
        self.assertTrue(sales.task_created)
        self.assertEqual(sales.due_hint, "Antes del viernes")
        self.assertEqual(len(sales.workflow_trace), 6)

        billing = runner.run_email_webhook(
            email_id="M2",
            sender="pagos@cliente.cl",
            subject="Factura duplicada",
            body="Cobro doble con tarjeta 4532 1100 2299 8844 para el 05/01.",
        )
        self.assertEqual(billing.category, "facturacion")
        self.assertIn("tarjeta", billing.pii_redacted)
        self.assertNotIn("4532 1100 2299 8844", billing.redacted_body)

        spam = runner.run_email_webhook(
            email_id="M3",
            sender="spam@promo.example",
            subject="Ganaste un premio cripto gratis",
            body="Haz clic aquí para reclamar tu herencia.",
        )
        self.assertEqual(spam.category, "spam")
        self.assertFalse(spam.task_created)

        digest = runner.get_digest()
        self.assertEqual(digest["kpis"]["total_emails"], 3)
        self.assertEqual(digest["kpis"]["tasks_created"], 2)
        self.assertEqual(digest["kpis"]["spam_quarantined"], 1)
        self.assertTrue(digest["sla_alert_triggered"])


if __name__ == "__main__":
    unittest.main()
