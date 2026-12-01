"""Dedicated STDIO MCP server for the Cloud FinOps Agent."""

import os
from contextlib import ExitStack
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from app.core.config import BACKEND_DIR
from app.finops.evidence import CalculatorExport
from app.finops.service import FinOpsService
from app.persistence.workflow import WorkflowStore


def create_service(*, database_url: str | None = None):
    data = Path(os.environ.get("FINOPS_DATA_DIR", BACKEND_DIR / "data" / "finops-mcp"))
    data = data.resolve()
    data.mkdir(parents=True, exist_ok=True)
    shared_default = BACKEND_DIR / "data" / "architecture-mcp" / "workflow.sqlite3"
    database = database_url or os.environ.get(
        "FINOPS_DATABASE_URL",
        os.environ.get("ARCHITECTURE_DATABASE_URL", f"sqlite:///{shared_default}"),
    )
    if database.startswith("postgresql://"):
        database = database.replace("postgresql://", "postgresql+psycopg://", 1)
    resources = ExitStack()
    store = WorkflowStore(database)
    resources.callback(store.engine.dispose)
    return FinOpsService(store, output_dir=data / "artifacts"), resources


def create_server(service):
    server = MCPServer(
        "Cloud FinOps Agent",
        instructions=(
            "Recibe únicamente handoffs aprobados del agente de Arquitectura. "
            "No inventes precios, consumos, presupuestos, conversiones ni descuentos. "
            "Codex opera AWS Pricing Calculator y registra aquí su evidencia real. "
            "La recepción no es aprobación económica y una evaluación parcial no "
            "puede aprobarse. Devuelve las correcciones a Codex; no llames directamente "
            "al MCP de Arquitectura."
        ),
    )

    def call(method, *args):
        try:
            return method(*args)
        except ValueError as error:
            raise ToolError(str(error)) from error

    @server.tool()
    def recibir_handoff_arquitectura(
        expediente_id: str, handoff: dict[str, Any]
    ) -> dict[str, Any]:
        """Valida y recibe una revisión exacta; devuelve el recibo para Codex."""
        return call(service.receive_handoff, expediente_id, handoff)

    @server.tool()
    def consultar_recepcion_finops(expediente_id: str, revision: int) -> dict:
        """Consulta recepción, handoff persistido, evidencias y análisis vigente."""
        return call(service.intake_status, expediente_id, revision)

    @server.tool()
    def validar_issue_finops(
        expediente_id: str, revision: int, issue: dict[str, Any]
    ) -> dict[str, Any]:
        """Valida el issue GitHub observado contra el handoff y recibos aprobados."""
        return call(service.register_issue, expediente_id, revision, issue)

    @server.tool()
    def preparar_plan_calculadora(expediente_id: str, revision: int) -> dict:
        """Prepara parámetros para Codex sin consultar ni calcular precios."""
        return call(service.prepare_calculator, expediente_id, revision)

    @server.tool()
    def generar_estimacion_aws(
        expediente_id: str,
        revision: int,
        evidencia: dict[str, Any] | None = None,
        exportacion_aws: CalculatorExport | None = None,
    ) -> dict[str, Any]:
        """Prepara AWS Calculator o importa el JSON oficial, respaldo CSV/PDF y campos observados."""
        return call(
            service.generate_aws_estimate,
            expediente_id,
            revision,
            evidencia,
            exportacion_aws,
        )

    @server.tool()
    def registrar_evidencia_calculadora(
        expediente_id: str, revision: int, evidencia: dict[str, Any]
    ) -> dict:
        """Registra evidencia real que coincide con el plan y la arquitectura."""
        return call(service.register_evidence, expediente_id, revision, evidencia)

    @server.tool()
    def ejecutar_analisis_finops(expediente_id: str, revision: int) -> dict:
        """Calcula indicadores derivados solo desde evidencias verificadas."""
        return call(service.run_analysis, expediente_id, revision)

    @server.tool()
    def consultar_resultado_finops(expediente_id: str, revision: int) -> dict:
        """Consulta cobertura, presupuesto y resultado económico vigente."""
        return call(service.result, expediente_id, revision)

    @server.tool()
    def generar_excel_costos(expediente_id: str, revision: int) -> dict[str, Any]:
        """Genera un único forecast.xlsx versionado desde evidencia persistida."""
        return call(service.generate_workbook, expediente_id, revision)

    @server.tool()
    def preparar_comentario_finops(
        expediente_id: str, revision: int, solicitud: dict[str, Any]
    ) -> dict[str, Any]:
        """Prepara un comentario trazable; Codex decide si lo publica en GitHub."""
        return call(service.prepare_comment, expediente_id, revision, solicitud)

    @server.tool()
    def emitir_decision_finops(
        expediente_id: str, revision: int, decision: dict[str, Any]
    ) -> dict:
        """Registra una decisión autorizada, independiente del recibo del handoff."""
        return call(service.decide, expediente_id, revision, decision)

    @server.tool()
    def generar_solicitud_correccion_arquitectura(
        expediente_id: str, revision: int, solicitud: dict[str, Any]
    ) -> dict:
        """Devuelve a Codex una FinOpsCorrectionRequest compatible con Arquitectura."""
        return call(service.correction_request, expediente_id, revision, solicitud)

    @server.tool()
    def preparar_devolucion_github(
        expediente_id: str,
        revision: int,
        solicitud_id: str,
        arquitecto_github: str,
    ) -> dict[str, Any]:
        """Prepara cierre requiere-ajustes y nuevo issue; Codex ejecuta el plan."""
        return call(
            service.prepare_correction_github,
            expediente_id,
            revision,
            solicitud_id,
            arquitecto_github,
        )

    @server.tool()
    def registrar_devolucion_github(
        expediente_id: str,
        revision: int,
        solicitud_id: str,
        recibo: dict[str, Any],
    ) -> dict[str, Any]:
        """Valida el cierre FinOps y el issue de corrección creados por Codex."""
        return call(
            service.register_correction_github,
            expediente_id,
            revision,
            solicitud_id,
            recibo,
        )

    @server.tool()
    def preparar_publicacion_finops_github(
        expediente_id: str, revision: int, decision_id: str
    ) -> dict[str, Any]:
        """Prepara archivos y PR solo para una evaluación completa autorizada."""
        return call(
            service.prepare_github_publication,
            expediente_id,
            revision,
            decision_id,
        )

    @server.tool()
    def registrar_pr_finops_github(
        expediente_id: str, revision: int, recibo: dict[str, Any]
    ) -> dict[str, Any]:
        """Valida el PR abierto por Codex contra archivos y hashes planificados."""
        return call(
            service.register_github_pull_request,
            expediente_id,
            revision,
            recibo,
        )

    @server.tool()
    def registrar_merge_finops_github(
        expediente_id: str, revision: int, recibo: dict[str, Any]
    ) -> dict[str, Any]:
        """Valida checks, merge y cierre del issue sin autoaprobación GitHub."""
        return call(service.register_github_merge, expediente_id, revision, recibo)

    @server.tool()
    def preparar_issue_ingenieria(
        expediente_id: str, revision: int, responsable_github: str
    ) -> dict[str, Any]:
        """Prepara el issue para Ingeniería únicamente después del merge FinOps."""
        return call(
            service.prepare_engineering_issue,
            expediente_id,
            revision,
            responsable_github,
        )

    @server.tool()
    def registrar_issue_ingenieria(
        expediente_id: str, revision: int, recibo: dict[str, Any]
    ) -> dict[str, Any]:
        """Valida el issue creado por Codex y libera el handoff a Ingeniería."""
        return call(service.register_engineering_issue, expediente_id, revision, recibo)

    @server.tool()
    def estimar_costos_catalogo(
        expediente_id: str, revision: int, arquitectura: dict[str, Any]
    ) -> dict[str, Any]:
        """Estima el costo mensual con las tarifas públicas de AWS del catálogo."""
        return call(
            service.estimate_with_catalog_rates, expediente_id, revision, arquitectura
        )

    @server.tool()
    def consultar_estimacion_catalogo(expediente_id: str, revision: int) -> dict:
        """Estimación con tarifas del catálogo y su decisión, si existen."""
        return call(service.catalog_estimate, expediente_id, revision)

    @server.tool()
    def decidir_estimacion_catalogo(
        expediente_id: str, revision: int, aprobar: bool, analista: str
    ) -> dict[str, Any]:
        """Registra la decisión del FinOps Analyst sobre la estimación."""
        return call(
            service.decide_catalog_estimate, expediente_id, revision, aprobar, analista
        )

    @server.tool()
    def entregar_a_ingenieria(
        expediente_id: str,
        revision: int,
        repositorio: str,
        issue_finops: int,
        asignado: str = "",
    ) -> dict[str, Any]:
        """Integra los costos en main por PR, cierra el issue de FinOps y crea el de
        Ingeniería. Es reanudable e idempotente."""
        return call(
            service.deliver_to_engineering,
            expediente_id,
            revision,
            repositorio,
            issue_finops,
            asignado,
        )

    @server.tool()
    def consultar_entrega_ingenieria(expediente_id: str, revision: int) -> dict:
        """Estado del handoff de GitHub hacia Ingeniería."""
        return call(service.engineering_github_handoff, expediente_id, revision)

    @server.tool()
    def obtener_handoff_ingenieria(expediente_id: str, revision: int) -> dict:
        """Entrega a Codex el contrato exacto listo para el MCP de Ingeniería."""
        return call(service.get_engineering_handoff, expediente_id, revision)

    @server.tool()
    def registrar_aceptacion_handoff_ingenieria(
        expediente_id: str, revision: int, recibo: dict[str, Any]
    ) -> dict[str, Any]:
        """Registra la recepción exacta y completa la etapa FinOps."""
        return call(service.accept_engineering_handoff, expediente_id, revision, recibo)

    @server.tool()
    def iniciar_trabajo_finops(
        expediente_id: str, actor: str, tipo_actor: str
    ) -> dict[str, Any]:
        """Inicia un intervalo medido de trabajo humano o del agente."""
        return call(service.start_work, expediente_id, actor, tipo_actor)

    @server.tool()
    def finalizar_trabajo_finops(session_id: str, actor: str) -> dict[str, Any]:
        """Cierra un intervalo medido sin inferir actividad no registrada."""
        return call(service.stop_work, session_id, actor)

    @server.tool()
    def consultar_metricas_finops(expediente_id: str) -> dict:
        """Consulta Lead Time, Process Time, espera, retrabajo y handoffs."""
        return call(service.metrics, expediente_id)

    @server.tool()
    def registrar_decision_analista(
        expediente_id: str,
        revision: int,
        aprobar: bool,
        analista: str,
        justificacion: str = "",
    ) -> dict:
        """Registra el sí/no del FinOps Analyst sobre el análisis vigente."""
        return call(
            service.analyst_decision,
            expediente_id,
            revision,
            aprobar,
            analista,
            justificacion,
        )

    @server.tool()
    def consultar_historial_finops(expediente_id: str, revision: int) -> dict:
        """Consulta recepción, plan, evidencias, análisis, decisiones y correcciones."""
        return call(service.history, expediente_id, revision)

    return server


def main():
    service, resources = create_service()
    try:
        create_server(service).run(transport="stdio")
    finally:
        resources.close()


if __name__ == "__main__":
    main()
