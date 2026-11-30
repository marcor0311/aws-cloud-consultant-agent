# Fallos encontrados y soluciones

## `RandomNumberGenerator` no contiene `GetBytes`

### Síntoma

Windows PowerShell rechazó:

```powershell
[Security.Cryptography.RandomNumberGenerator]::GetBytes(48)
```

La sobrecarga estática no existe en algunas versiones de .NET usadas por
Windows PowerShell. El mensaje posterior «claves configuradas» era engañoso: los
nombres podían existir con valores vacíos.

### Solución

Crear una instancia, llenar un arreglo de bytes y cerrarla:

```powershell
$bytes = New-Object byte[] 48
$rng = [Security.Cryptography.RandomNumberGenerator]::Create()
try { $rng.GetBytes($bytes) } finally { $rng.Dispose() }
$secret = [Convert]::ToBase64String($bytes)
```

`bootstrap-local.ps1` ya usa este método y no reemplaza secretos existentes.

## `Ya existe un worker local para esta base de datos`

### Causa

Ya había otro proceso `app.worker` con el bloqueo exclusivo de la misma base.
En Windows pueden verse dos procesos Python (lanzador del entorno virtual e
intérprete), aunque representen una sola ejecución lógica.

### Solución

No iniciar un segundo worker. Conservar una sola terminal visible. Si se desea
reiniciar, detener el anterior con `Ctrl+C`, comprobar que terminó y ejecutar:

```powershell
Set-Location .\project\backend
.\.venv\Scripts\python.exe -m app.worker
```

## PostgreSQL responde en PowerShell pero el MCP agota el tiempo

### Causa confirmada

El AppContainer de Codex Desktop no tenía permiso de loopback hacia
`127.0.0.1:55432`. El servidor MCP iniciaba, intentaba abrir PostgreSQL y moría
antes de responder a `initialize`. Ejecutar el worker no corrige este permiso.

### Solución segura

1. Cerrar Codex Desktop.
2. Abrir PowerShell como administrador.
3. Obtener los paquetes y sus SID; no copiar los SID de otra computadora:

```powershell
Get-AppxPackage | Where-Object {
  $_.Name -like 'OpenAI.Codex*' -or $_.Name -like 'OpenAI.CodexPrimaryRuntime*'
} | Select-Object Name, PackageFamilyName, PackageSid
```

4. Por cada `PackageSid` obtenido, ejecutar desde `cmd.exe` a través de
   PowerShell elevado:

```powershell
cmd /c "CheckNetIsolation.exe LoopbackExempt -a -p=S-1-15-2-..."
```

5. Confirmar la lista y reiniciar Codex:

```powershell
CheckNetIsolation.exe LoopbackExempt -s
```

La variante `-n=OpenAI.Codex_...` produjo «Parámetros no válidos» en esta
instalación. La corrección comprobada fue usar `-p=<PackageSid>`.

## MCP configurado pero no expuesto en el chat

### Explicación

El registro local y el inventario cargado por una conversación no son lo mismo.
Después de `codex mcp add`, Codex Desktop debe reiniciarse y puede ser necesario
abrir un chat nuevo para que el inventario se regenere.

Una importación directa de Python no demuestra MCP. La validación correcta es:

1. iniciar el proceso configurado;
2. negociar `initialize`;
3. ejecutar `tools/list`;
4. ejecutar `tools/call`;
5. recibir una respuesta MCP estructurada.

## `engagement_calendar` responde con error genérico

El servidor y el protocolo funcionan; `initialize` y `tools/list` completaron.
`consultar_horarios` necesita una sesión de correo/Google verificada. Sin OAuth
real puede devolver `Error executing tool consultar_horarios`. Esto es una
integración externa pendiente, no un fallo de los otros seis agentes ni de
PostgreSQL.

Revisar las rutas privadas `google/oauth-client.json` y tokens descritas en
`config/local-secrets.example/README.md`. No guardar esos archivos en Git.

## FinOps o Ingeniería dicen «no encontrado»

Una consulta de lectura con un UUID inexistente debe devolver un error de
negocio. Si el servidor negoció y respondió, esto confirma transporte y
validación; no indica una falla de conexión. Para verificar datos reales primero
debe existir un handoff aprobado de la etapa anterior.

## Integraciones reportadas como `false`

`consultar_integraciones` distingue infraestructura base de proveedores
externos. PostgreSQL puede estar activo aunque Google, Slack, Pub/Sub, GitHub,
webhooks, transcripciones o inferencia estén deshabilitados. No convertir esos
indicadores en `true` sin credenciales y una prueba real.

## Comprobación mínima de PostgreSQL

```powershell
docker compose --env-file "$HOME\.config\aws-cloud-consultant-agent\dev\docker.env" `
  -f .\project\compose.delivery.yml ps
```

El estado esperado del servicio `postgres` es `Up ... (healthy)`. El puerto se
publica solo en `127.0.0.1:55432`; no debe abrirse a la red local.

