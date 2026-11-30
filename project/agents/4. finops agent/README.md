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

Contrato funcional: [issues.md](../../../issues.md#4-finops-analyst--costos).
La numeración identifica al agente dentro del registro; no es un paquete Python.
