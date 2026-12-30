# Arquitectura Técnica — AgenteN8N

## 1. Estrategia Dual (n8n Real + Ejecutor Local)

Los archivos en `workflows/*.json` cumplen el esquema de exportación oficial de **n8n** (`name`, `nodes`, `connections`, `settings`), por lo que pueden importarse directamente en una instancia local o cloud de n8n.

Para facilitar pruebas automatizadas, CI y demostración en portafolio sin infraestructura externa, el repositorio incluye:
- **`src/n8n_validator.py`**: audita integridad estructural (triggers, IDs/nombres únicos, integridad de todas las aristas en `connections`) y escanea contra secretos hardcodeados (`sk-`, `ghp_`, `AKIA`, `Bearer` literales).
- **`src/workflow_runner.py`**: ejecuta localmente el mismo grafo del workflow `01_triaje_correos_webhook.json`, registrando el paso exacto por cada nodo y alimentando el consolidado diario del workflow `03_resumen_diario_bandeja.json`.

## 2. Contratos HTTP (`src/server.py`)

- `GET /` — Interfaz web servida con `Content-Security-Policy`, `X-Content-Type-Options: nosniff` y `X-Frame-Options: DENY`.
- `GET /api/health` — Estado del servicio y auditoría en tiempo real de todos los `.json` en `workflows/`.
- `GET /api/workflows/<filename>` — Descarga protegida mediante lista blanca estricta (previene *path traversal*).
- `POST /api/webhook/email` — Recibe un correo (`{"sender", "subject", "body"}`) o lote (`{"emails": [...]}`) hasta 20 correos / 64 KB.
- `GET /api/digest` — Devuelve KPIs de bandeja, bandera `sla_alert_triggered`, tareas priorizadas y `digest_markdown`.
- `POST /api/reset` — Limpia el historial de la sesión local.

## 3. Cómo Importar en n8n

1. Abre tu instancia de n8n → **Workflows** → menú **Import from File**.
2. Carga los 3 archivos de `workflows/`.
3. Define la variable de entorno `AGENTEN8N_BASE_URL` en n8n (sin hardcodear tokens en los nodos) si deseas conectar los workflows `02` y `03` contra este servicio.
