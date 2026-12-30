# AgenteN8N — Triaje Inteligente de Correos y Seguimiento de Tareas

Proyecto de **automatización agéntica orientada a eventos con n8n** que incluye **3 workflows `.json` reales listos para importar en n8n**, un **validador estructural y de seguridad en Python puro**, y una **interfaz web + webhook local** para ejecutar y demostrar el flujo paso a paso sin necesitar servidor n8n pago.

## Workflows Incluidos (`workflows/`)

1. **[`01_triaje_correos_webhook.json`](workflows/01_triaje_correos_webhook.json)**: recibe correos por Webhook, aplica guardrail de PII, clasifica intención (`ventas`, `soporte`, `facturacion`, `spam`), extrae urgencia/plazo, enruta mediante nodo **Switch** a la acción correspondiente (tarea + borrador o cuarentena) y responde el webhook con traza.
2. **[`02_seguimiento_tareas_sla.json`](workflows/02_seguimiento_tareas_sla.json)**: trigger horario (Cron) que consulta la bandeja de tareas y dispara alerta si existen tareas de prioridad alta pendientes.
3. **[`03_resumen_diario_bandeja.json`](workflows/03_resumen_diario_bandeja.json)**: trigger diario (08:30) que consolida KPIs de bandeja y publica un boletín ejecutivo en Markdown.

```mermaid
flowchart LR
    WH["Webhook Correo Entrante"] --> PII["Guardrail Validar y Proteger PII"]
    PII --> CLS["Clasificar Intención, Urgencia y Plazo"]
    CLS --> SW{"Switch Categoría"}
    SW -->|"ventas"| V["Crear Oportunidad + Borrador Ventas"]
    SW -->|"soporte"| S["Crear Ticket + Borrador Soporte"]
    SW -->|"facturacion"| F["Crear Tarea Facturación"]
    SW -->|"spam"| SP["Cuarentena Spam Sin Respuesta"]
    V --> RESP["Responder Webhook + Resumen Diario"]
    S --> RESP
    F --> RESP
    SP --> RESP
```

## Estructura del Repositorio

```text
AgenteN8N/
├── workflows/
│   ├── 01_triaje_correos_webhook.json # Importable en n8n (Webhook + Switch + Respond)
│   ├── 02_seguimiento_tareas_sla.json # Importable en n8n (Cron + HTTP + IF SLA)
│   └── 03_resumen_diario_bandeja.json # Importable en n8n (Cron 08:30 + Digest Markdown)
├── web/
│   └── index.html                     # Panel interactivo de workflows, webhook y resumen diario
├── data/
│   └── ejemplo_correos.json           # Lote de 4 correos (Ventas, Soporte, Facturación+PII, Spam)
├── docs/
│   └── ARCHITECTURE.md                # Detalle técnico de nodos, validador y contratos HTTP
├── src/
│   ├── n8n_validator.py               # Valida nodos, conexiones, triggers y cero secretos embebidos
│   ├── email_triage.py                # Clasificador, extractor de plazos, PII y boletín Markdown
│   ├── workflow_runner.py             # Ejecutor paso a paso sincronizado con el workflow 01
│   ├── server.py                      # Servidor HTTP local (GET /, /api/health, /api/digest, POST /api/webhook/email)
│   └── cli.py                         # CLI (--validate-workflows, --demo, --input-file)
└── tests/
    ├── test_workflows_and_triage.py
    └── test_server.py
```

## Inicio Rápido

Requiere únicamente **Python 3.9+** (cero dependencias externas obligatorias).

### 1. Levantar el Panel Web y Webhook Local

```bash
python3 -m src.server --port 8090
```

Abre `http://127.0.0.1:8090` para:
- Ver los **3 workflows `.json` validados** y descargarlos listos para importar en n8n (`Workflows > Import from File`).
- Disparar correos de prueba o el **Lote Demo (4 correos)** y observar el recorrido nodo a nodo, el borrador de respuesta y el **Resumen Diario en vivo**.

### 2. Validar los Workflows n8n y Correr Demo por CLI

```bash
python3 -m src.cli --validate-workflows
python3 -m src.cli --demo
```

### 3. Pruebas Automatizadas

```bash
python3 -m unittest discover -s tests -v
```
