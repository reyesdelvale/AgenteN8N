"""Micro-servicio HTTP local e interfaz web para AgenteN8N (Triaje de Correos y Tareas).

Endpoints:
- GET  /                          -> Interfaz web (web/index.html)
- GET  /api/health                -> Estado y auditoría en vivo de los workflows .json
- GET  /api/workflows/<filename>  -> Descarga segura (lista blanca) del .json importable en n8n
- POST /api/webhook/email         -> Gatilla el workflow 01 (1 correo o lote 'emails')
- GET  /api/digest                -> Ejecuta el workflow 03 (KPIs + boletín diario Markdown)
- POST /api/reset                 -> Limpia la bandeja de sesión local
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from .n8n_validator import validate_workflows_dir
from .workflow_runner import DEFAULT_WORKFLOWS_DIR, N8NLocalRunner

MAX_BODY_BYTES = 64 * 1024
MAX_BATCH_EMAILS = 20
WEB_INDEX_PATH = Path(__file__).resolve().parent.parent / "web" / "index.html"


def make_handler(
    *,
    workflows_dir: Path | str = DEFAULT_WORKFLOWS_DIR,
    index_path: Path = WEB_INDEX_PATH,
) -> type[BaseHTTPRequestHandler]:
    wf_dir = Path(workflows_dir)
    runner = N8NLocalRunner(workflows_dir=wf_dir)
    lock = threading.Lock()
    allowed_workflow_files = {p.name: p for p in sorted(wf_dir.glob("*.json"))}

    class N8NRequestHandler(BaseHTTPRequestHandler):
        server_version = "AgenteN8NHTTP/1.0"

        def log_message(self, format: str, *args: Any) -> None:  # noqa: A002
            if os.environ.get("N8N_QUIET_LOGS") == "1":
                return
            super().log_message(format, *args)

        def _send_security_headers(self, *, is_html: bool = False) -> None:
            self.send_header("X-Content-Type-Options", "nosniff")
            self.send_header("X-Frame-Options", "DENY")
            self.send_header("Referrer-Policy", "no-referrer")
            if is_html:
                self.send_header(
                    "Content-Security-Policy",
                    "default-src 'self'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src 'self' data:;",
                )

        def _send_json(self, status: HTTPStatus, payload: dict[str, Any]) -> None:
            body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
            self.send_response(status)
            self._send_security_headers()
            self.send_header("Content-Type", "application/json; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _send_bytes(self, content: bytes, content_type: str, *, is_html: bool = False, download_name: str | None = None) -> None:
            self.send_response(HTTPStatus.OK)
            self._send_security_headers(is_html=is_html)
            self.send_header("Content-Type", content_type)
            if download_name:
                self.send_header("Content-Disposition", f'attachment; filename="{download_name}"')
            self.send_header("Content-Length", str(len(content)))
            self.end_headers()
            self.wfile.write(content)

        def do_GET(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0]
            if path in {"/", "/index.html"}:
                if not index_path.is_file():
                    self._send_json(HTTPStatus.NOT_FOUND, {"error": "Interfaz web no encontrada."})
                    return
                self._send_bytes(index_path.read_bytes(), "text/html; charset=utf-8", is_html=True)
                return

            if path == "/api/health":
                audits = [a.to_dict() for a in validate_workflows_dir(wf_dir)]
                self._send_json(
                    HTTPStatus.OK,
                    {
                        "status": "ok",
                        "service": "agenten8n-email-triage",
                        "workflows": audits,
                        "all_workflows_valid": all(a["valid"] for a in audits),
                    },
                )
                return

            if path == "/api/digest":
                with lock:
                    digest = runner.get_digest()
                self._send_json(HTTPStatus.OK, digest)
                return

            if path.startswith("/api/workflows/"):
                requested_name = path[len("/api/workflows/"):]
                # Lista blanca estricta: previene path traversal
                if requested_name in allowed_workflow_files:
                    target = allowed_workflow_files[requested_name]
                    self._send_bytes(
                        target.read_bytes(),
                        "application/json; charset=utf-8",
                        download_name=requested_name,
                    )
                    return
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Workflow no encontrado."})
                return

            self._send_json(HTTPStatus.NOT_FOUND, {"error": "Ruta no encontrada."})

        def do_POST(self) -> None:  # noqa: N802
            path = self.path.split("?", 1)[0]
            if path == "/api/reset":
                with lock:
                    runner.reset_history()
                    digest = runner.get_digest()
                self._send_json(HTTPStatus.OK, {"status": "reset", "digest": digest})
                return

            if path != "/api/webhook/email":
                self._send_json(HTTPStatus.NOT_FOUND, {"error": "Ruta no encontrada."})
                return

            raw_length = self.headers.get("Content-Length")
            if raw_length is None:
                self._send_json(HTTPStatus.LENGTH_REQUIRED, {"error": "Falta Content-Length."})
                return
            try:
                content_length = int(raw_length)
            except ValueError:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Content-Length inválido."})
                return
            if content_length <= 0:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "El cuerpo está vacío."})
                return
            if content_length > MAX_BODY_BYTES:
                self._send_json(
                    HTTPStatus.REQUEST_ENTITY_TOO_LARGE,
                    {"error": f"El payload supera {MAX_BODY_BYTES} bytes."},
                )
                return

            try:
                payload = json.loads(self.rfile.read(content_length).decode("utf-8"))
            except (UnicodeDecodeError, json.JSONDecodeError):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "JSON UTF-8 inválido."})
                return

            if not isinstance(payload, dict):
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "El JSON raíz debe ser un objeto."})
                return

            if "emails" in payload:
                items = payload["emails"]
                if not isinstance(items, list) or not items:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": "'emails' debe ser una lista no vacía."})
                    return
                if len(items) > MAX_BATCH_EMAILS:
                    self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"Máximo {MAX_BATCH_EMAILS} correos por lote."})
                    return
                with lock:
                    results = []
                    for idx, item in enumerate(items, start=1):
                        if not isinstance(item, dict):
                            self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"El correo #{idx} debe ser un objeto."})
                            return
                        subject = str(item.get("subject") or "").strip()
                        body = str(item.get("body") or "").strip()
                        if not subject and not body:
                            self._send_json(HTTPStatus.BAD_REQUEST, {"error": f"El correo #{idx} requiere asunto o cuerpo."})
                            return
                        outcome = runner.run_email_webhook(
                            email_id=item.get("email_id"),
                            sender=str(item.get("sender") or "cliente@example.com"),
                            subject=subject,
                            body=body,
                        )
                        results.append(outcome.to_dict())
                    digest = runner.get_digest()
                self._send_json(HTTPStatus.OK, {"count": len(results), "results": results, "digest": digest})
                return

            subject = str(payload.get("subject") or "").strip()
            body = str(payload.get("body") or "").strip()
            if not subject and not body:
                self._send_json(HTTPStatus.BAD_REQUEST, {"error": "Debes enviar al menos 'subject' o 'body'."})
                return

            with lock:
                outcome = runner.run_email_webhook(
                    email_id=payload.get("email_id"),
                    sender=str(payload.get("sender") or "cliente@example.com"),
                    subject=subject,
                    body=body,
                )
                digest = runner.get_digest()
            self._send_json(HTTPStatus.OK, {"result": outcome.to_dict(), "digest": digest})

    return N8NRequestHandler


def create_server(host: str = "127.0.0.1", port: int = 8090, *, workflows_dir: Path | str = DEFAULT_WORKFLOWS_DIR) -> ThreadingHTTPServer:
    handler = make_handler(workflows_dir=workflows_dir)
    return ThreadingHTTPServer((host, port), handler)


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python3 -m src.server",
        description="Levanta el panel web y webhook local de AgenteN8N.",
    )
    parser.add_argument("--host", default=os.environ.get("HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.environ.get("PORT", "8090")))
    return parser


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    server = create_server(host=args.host, port=args.port)
    actual_port = server.server_address[1]
    print(f"AgenteN8N (Triaje de Correos y Tareas) activo en http://{args.host}:{actual_port}")
    print("Presiona Ctrl+C para detener el servidor.")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nServidor detenido.")
    finally:
        server.server_close()
    return 0


if __name__ == "__main__":
    sys.exit(main())
