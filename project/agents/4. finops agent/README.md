# 4. FinOps Agent

**Responsabilidad:** Validación de costos.

Trabaja con el FinOps Analyst desde un cliente MCP. Recibe la arquitectura
aprobada, recursos, región, supuestos y presupuesto. Debe generar la estimación
de AWS Pricing Calculator y el Excel de costos, validar coherencia y presupuesto
y, tras la aprobación humana, entregar ambos insumos a Ingeniería. Si requiere
ajustes, devuelve el trabajo a Arquitectura con referencias a la revisión.

## Runtime

El [código de FinOps](backend/finops/) incluye la recepción, la evaluación,
el workbook y el servidor MCP. El comando del backend
`python -m app.finops.mcp_server` inicia el servidor por STDIO.
Ver [alcance y evidencia de precios](../../../docs/agent4-finops-plan.md).

## Estimaciones y forecast

1. Llama `generar_estimacion_aws` para obtener región, servicio, configuración y
   consumos. Usa los medidores de los perfiles baseline y asigna cada consumo
   compartido al recurso que lo paga para evitar duplicarlo. Los roles de IAM se
   registran como recursos sin costo directo.
2. Codex configura una estimación de AWS Pricing Calculator por recurso
   facturable. Guarda el enlace y descarga el JSON y un CSV o PDF. Llama de nuevo
   a la herramienta con `exportacion_aws`, incluyendo el JSON original, el
   respaldo en base64 y el mapeo exacto de cada dimensión a su fila de servicio
   y campo de la exportación. `display_template` usa `{quantity}` para el valor
   mensual del plan. Por ejemplo, `{quantity} GB per month` para un campo de
   almacenamiento expresado en GB. Para la duración media de Lambda, pasa en
   `per_dimension_id` el identificador de la dimensión de invocaciones.
3. Ejecuta `ejecutar_analisis_finops` y `generar_excel_costos`. El Excel señala
   los recursos que todavía requieren evidencia. Solo una evaluación completa
   dentro del presupuesto y autorizada permite preparar el PR. La publicación
   incluye el Excel, los enlaces a las estimaciones y los respaldos importados.

Contrato funcional: [issues.md](../../../issues.md#4-finops-analyst--costos).
La numeración identifica al agente dentro del registro; no es un paquete Python.
