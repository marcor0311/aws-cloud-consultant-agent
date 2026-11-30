# Agentes del proceso

| Etapa | Agente | Código de la etapa |
| --- | --- | --- |
| 1 | [Calendar Assistant](1.%20calendar%20assistant/README.md) | [Agenda y voz](1.%20calendar%20assistant/src/) y [preparación ejecutiva](1.%20calendar%20assistant/backend/preparation/) |
| 2 | [Meeting Assistant](2.%20meeting%20assistant/README.md) | [Priorización, apertura aprobada y entrega a Arquitectura](2.%20meeting%20assistant/backend/project_opening/) |
| 3 | [Architecture Agent](3.%20architecture%20agent/README.md) | [Diseño, revisión y entrega a FinOps](3.%20architecture%20agent/backend/architecture/) |
| 4 | [FinOps Agent](4.%20finops%20agent/README.md) | [Evaluación, Excel y entrega de costos](4.%20finops%20agent/backend/finops/) |
| 5 | [Terraform Agent](5.%20terraform%20agent/README.md) | [Ingeniería, Terraform, emulador y publicación](5.%20terraform%20agent/backend/delivery/) |
| 6 | [Project Closure Agent](6.%20project%20closure%20agent/README.md) | [Informe ejecutivo, revisión y cierre](6.%20project%20closure%20agent/backend/delivery/) |

La agenda de voz conserva su entorno Python propio. Los módulos bajo
`backend/` usan las dependencias del backend compartido y se importan como
`app.*`. Los comandos locales del [backend](../backend/README.md) siguen
siendo los puntos de entrada para sus servicios, worker y servidores MCP.

El [backend](../backend/) reúne HTTP, OTP, persistencia, integraciones,
orquestación, contratos compartidos y pruebas de integración. La
[arquitectura local](../../docs/architecture.md) describe las dependencias
y los [issues](../../issues.md) especifican las seis etapas.
