"""Pruebas de integración HTTP para AgenteN8N (webhook, descarga de workflows y digest)."""

from __future__ import annotations

import json
import os
import threading
import unittest
import urllib.error
import urllib.request

from src.server import create_server


def _http(url: str, *, method: str = "GET", payload: dict | None = None) -> tuple[int, dict | str]:
    headers: dict[str, str] = {}
    body = None
    if payload is not None:
        body = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=body, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=5) as resp:
            raw = resp.read().decode("utf-8")
            ctype = resp.headers.get("Content-Type", "")
            return resp.status, json.loads(raw) if "application/json" in ctype else raw
    except urllib.error.HTTPError as exc:
        return exc.code, json.loads(exc.read().decode("utf-8"))


class TestN8NServer(unittest.TestCase):
    def setUp(self) -> None:
        os.environ["N8N_QUIET_LOGS"] = "1"
        self.server = create_server(host="127.0.0.1", port=0)
        self.base_url = f"http://127.0.0.1:{self.server.server_address[1]}"
        self.thread = threading.Thread(target=self.server.serve_forever, daemon=True)
        self.thread.start()

    def tearDown(self) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=2)

    def test_health_ui_and_safe_workflow_download(self) -> None:
        st, html = _http(f"{self.base_url}/")
        self.assertEqual(st, 200)
        self.assertIn("AgenteN8N", html)

        hst, health = _http(f"{self.base_url}/api/health")
        self.assertEqual(hst, 200)
        self.assertTrue(health["all_workflows_valid"])
        self.assertEqual(len(health["workflows"]), 3)

        wst, wf = _http(f"{self.base_url}/api/workflows/01_triaje_correos_webhook.json")
        self.assertEqual(wst, 200)
        self.assertEqual(wf["name"], "01 - Triaje Inteligente de Correos y Tareas")

        # Bloquea path traversal fuera de la lista blanca
        bad_st, _ = _http(f"{self.base_url}/api/workflows/..%2FREADME.md")
        self.assertEqual(bad_st, 404)

    def test_webhook_email_updates_digest_and_reset(self) -> None:
        st, data = _http(
            f"{self.base_url}/api/webhook/email",
            method="POST",
            payload={
                "sender": "ops@empresa.cl",
                "subject": "Error 500 crítico hoy",
                "body": "El portal de reportes está caído hoy mismo.",
            },
        )
        self.assertEqual(st, 200)
        self.assertEqual(data["result"]["category"], "soporte")
        self.assertEqual(data["result"]["priority"], "alta")
        self.assertEqual(data["digest"]["kpis"]["total_emails"], 1)

        rst, rdata = _http(f"{self.base_url}/api/reset", method="POST")
        self.assertEqual(rst, 200)
        self.assertEqual(rdata["digest"]["kpis"]["total_emails"], 0)


if __name__ == "__main__":
    unittest.main()
