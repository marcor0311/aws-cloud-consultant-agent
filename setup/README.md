# Configuración local del sistema multiagente

Esta carpeta documenta y automatiza la preparación local verificada el 29 de
noviembre de 2026. El resultado esperado es:

- PostgreSQL 16 en Docker, accesible solo por `127.0.0.1:55432`.
- El workflow global en modo `live`, con LangGraph y persistencia PostgreSQL.
- Un único worker local procesando la cola.
- Siete servidores MCP independientes registrados en Codex Desktop.
- Secretos fuera del repositorio.

La configuración no despliega AWS, no ejecuta Terraform y no crea ni modifica
issues, PRs o repositorios remotos.

## Componentes

| Nombre MCP | Responsabilidad | Módulo |
| --- | --- | --- |
| `workflow_control` | Orquestación global y estado LangGraph | `app.mcp_server` |
| `engagement_calendar` | Agente 1, agenda y cliente | `src.tools.calendar_mcp` |
| `executive_direction` | Agente 2, decisión ejecutiva | `src/agent.py mcp` |
| `aws_architecture` | Agente 3, arquitectura | `app.architecture.mcp_server` |
| `aws_finops` | Agente 4, FinOps | `app.finops.mcp_server` |
| `aws_engineering` | Agente 5, ingeniería | `app.delivery.engineering_mcp` |
| `project_closure` | Agente 6, informe y cierre | `app.delivery.mcp` |

Codex opera las herramientas. Los agentes no se llaman directamente entre sí.
LangGraph controla la etapa y PostgreSQL conserva eventos, handoffs, métricas,
trabajos e idempotencia.

## Requisitos

- Windows 10/11 con PowerShell 5.1 o 7.
- Docker Desktop con motor Linux activo.
- Python compatible con el proyecto.
- Codex Desktop y su comando `codex` disponibles.
- Entornos virtuales del backend y del agente 1.

Comprobar Docker:

```powershell
docker --version
docker compose version
docker info
```

Preparar los entornos si todavía no existen:

```powershell
Set-Location '<RUTA>\aws-cloud-consultant-agent\project\backend'
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt

Set-Location '..\agents\1. calendar assistant'
uv sync
```

## Preparación inicial

Desde la raíz del repositorio:

```powershell
Set-Location '<RUTA>\aws-cloud-consultant-agent'
.\setup\bootstrap-local.ps1
```

El script solicita la contraseña local de PostgreSQL sin imprimirla, crea solo
los archivos privados que falten, inicia el contenedor y prepara el esquema de
entrega. No reemplaza un `secrets.env` existente.

Para una instalación preparada manualmente antes de existir esta carpeta, se
puede ejecutar el mismo comando indicando **la contraseña que ya utiliza el
contenedor**. Así se crea `docker.env` sin cambiar los valores presentes en
`secrets.env`. Una contraseña diferente no cambia la del volumen existente y la
comprobación de conexión fallará de forma visible.

Archivos privados creados fuera de Git:

```text
~/.config/aws-cloud-consultant-agent/dev/
├── secrets.env
└── docker.env
```

`docker.env` permite volver a iniciar Compose sin escribir la contraseña:

```powershell
docker compose --env-file "$HOME\.config\aws-cloud-consultant-agent\dev\docker.env" `
  -f .\project\compose.delivery.yml up -d --wait
```

Registrar o actualizar los siete servidores MCP:

```powershell
.\setup\register-mcps.ps1
```

Reiniciar Codex Desktop después de cambiar el registro MCP.

## Worker

El worker es necesario para procesar trabajos encolados, pero no para que un
servidor MCP complete `initialize` o una consulta de lectura sin trabajos.

Ejecutarlo en una terminal visible y mantenerla abierta:

```powershell
Set-Location .\project\backend
.\.venv\Scripts\python.exe -m app.worker
```

Solo debe existir un worker para la misma base. Para detenerlo, usar `Ctrl+C`.

## Verificación rápida

```powershell
Set-Location '<RUTA>\aws-cloud-consultant-agent'
.\setup\verify-local.ps1
```

Luego pedir a Codex una prueba de protocolo real:

```text
Verifica los siete MCP mediante protocolo real sobre stdio. Para cada servidor
ejecuta initialize y tools/list, y una única consulta de lectura segura. No
importes sus funciones Python directamente y no crees datos de negocio.
```

Resultado verificado en esta instalación:

| Servidor | Versión MCP | Herramientas | Lectura segura |
| --- | ---: | ---: | --- |
| `workflow_control` | `2025-11-25` | 44 | `consultar_integraciones`: PostgreSQL activo, cola vacía |
| `executive_direction` | `2025-11-25` | 10 | Cola de proyectos vacía |
| `aws_architecture` | `2025-11-25` | 22 | Catálogo con 3 baselines |
| `aws_finops` | `2025-11-25` | 25 | Recepción inexistente para ID de prueba |
| `aws_engineering` | `2025-11-25` | 8 | Entrada inexistente para UUID de prueba |
| `project_closure` | `2025-11-25` | 7 | 0 expedientes |
| `engagement_calendar` | `2025-11-25` | 9 | Protocolo correcto; Google pendiente |

Los conteos pueden crecer cuando se agreguen herramientas. Lo importante es que
`initialize`, `tools/list` y la llamada segura respondan mediante MCP real.

Si `verify-local.ps1` se ejecuta dentro de un entorno aislado que no expone el
comando Docker, mostrará una advertencia. Repita esa comprobación en PowerShell
normal; la evidencia definitiva es que Compose muestre PostgreSQL como `healthy`.

## Estado confirmado y estado pendiente

Confirmado:

- Los siete procesos MCP negocian por STDIO.
- `workflow_control` se conecta a PostgreSQL desde Codex Desktop.
- LangGraph está en modo `live` y la cola puede consultarse.
- Los MCP especializados exponen sus herramientas reales.

Pendiente de credenciales o configuración externa:

- Google Calendar y correo del agente 1.
- GitHub MCP, OAuth/webhooks y permisos de repositorios.
- Slack y Pub/Sub.
- Captura de transcripciones.
- Precios o servicios AWS que requieran evidencia externa.
- Inferencia automática del workflow. Codex puede seguir razonando y operando
  los MCP aunque `WORKFLOW_INFERENCE_ENABLED=0`.

Véase [solución de problemas](TROUBLESHOOTING.md) para los fallos encontrados y
su corrección.

