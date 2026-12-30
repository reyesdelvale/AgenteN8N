"""Interfaz CLI para validar workflows n8n y ejecutar triaje de correos en local."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

from .n8n_validator import validate_workflows_dir
from .workflow_runner import DEFAULT_WORKFLOWS_DIR, N8NLocalRunner

DEFAULT_SAMPLE_EMAILS = Path(__file__).resolve().parent.parent / "data" / "ejemplo_correos.json"


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="python3 -m src.cli",
        description="AgenteN8N — Validador de workflows n8n y ejecutor local de triaje de correos.",
    )
    parser.add_argument("--validate-workflows", action="store_true", help="Audita todos los .json en workflows/.")
    parser.add_argument("--demo", action="store_true", help="Procesa los 4 correos de ejemplo y genera el resumen diario.")
    parser.add_argument("--input-file", type=Path, default=None, help="Archivo JSON con lista de correos a procesar.")
    parser.add_argument("--json", action="store_true", dest="as_json", help="Imprime salida en formato JSON.")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.validate_workflows:
        audits = validate_workflows_dir(DEFAULT_WORKFLOWS_DIR)
        if args.as_json:
            print(json.dumps([a.to_dict() for a in audits], ensure_ascii=False, indent=2))
        else:
            for a in audits:
                status = "OK" if a.valid else "ERROR"
                print(f"[{status}] {a.filename} — {a.name} ({a.node_count} nodos, {a.connection_count} conexiones)")
                for err in a.errors + a.security_warnings:
                    print(f"   ! {err}")
        return 0 if all(a.valid for a in audits) else 1

    if args.demo or args.input_file:
        target = args.input_file or DEFAULT_SAMPLE_EMAILS
        emails = json.loads(target.read_text(encoding="utf-8"))
        if isinstance(emails, dict):
            emails = [emails]
        runner = N8NLocalRunner()
        outcomes = [
            runner.run_email_webhook(
                email_id=item.get("email_id"),
                sender=item.get("sender", "cliente@example.com"),
                subject=item.get("subject", ""),
                body=item.get("body", ""),
            )
            for item in emails
        ]
        digest = runner.get_digest()

        if args.as_json:
            print(
                json.dumps(
                    {"outcomes": [o.to_dict() for o in outcomes], "digest": digest},
                    ensure_ascii=False,
                    indent=2,
                )
            )
            return 0

        for o in outcomes:
            route = " -> ".join(s["node_name"] for s in o.workflow_trace)
            print(f"=== {o.email_id} | {o.category.upper()} ({o.priority}) ===")
            print(f"Asunto : {o.subject}")
            print(f"Cola   : {o.queue} | Plazo: {o.due_hint}")
            print(f"Ruta   : {route}")
            print(f"Borrador:\n{o.reply_draft}\n")
        print(digest["digest_markdown"])
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
