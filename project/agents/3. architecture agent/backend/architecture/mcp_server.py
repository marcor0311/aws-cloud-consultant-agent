"""Dedicated offline STDIO MCP server for the Cloud Architecture Agent."""

import os
from contextlib import ExitStack
from pathlib import Path
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from app.architecture.catalog import BaselineCatalog
from app.architecture.graph import build_graph
from app.architecture.models import ArchitecturePackage
from app.architecture.service import ArchitectureService
from app.core.config import BACKEND_DIR
from app.integrations.langgraph import LangGraphExecution
from app.persistence.checkpoints import open_checkpointer
from app.persistence.workflow import WorkflowStore

WORKSPACE = BACKEND_DIR.parents[2]
BASELINES = WORKSPACE / "aws-cloud-consultant-baseline-modules"


def create_service(
    *,
    database_url: str | None = None,
    checkpoint_path: Path | None = None,
    checkpoint_url: str | None = None,
    baseline_root: Path = BASELINES,
):
    data = Path(
        os.environ.get(
            "ARCHITECTURE_DATA_DIR", BACKEND_DIR / "data" / "architecture-mcp"
        )
    ).resolve()
    data.mkdir(parents=True, exist_ok=True)
    resources = ExitStack()
    database = database_url or os.environ.get(
        "ARCHITECTURE_DATABASE_URL", f"sqlite:///{data / 'workflow.sqlite3'}"
    )
    if database.startswith("postgresql://"):
        database = database.replace("postgresql://", "postgresql+psycopg://", 1)
    store = WorkflowStore(database)
    resources.callback(store.engine.dispose)
    configured_checkpoint = checkpoint_url or os.environ.get(
        "ARCHITECTURE_CHECKPOINT_URL", ""
    )
    if not configured_checkpoint:
        configured_checkpoint = (
            str(checkpoint_path)
            if checkpoint_path
            else (
                database.replace("postgresql+psycopg://", "postgresql://", 1)
                if database.startswith("postgresql+")
                else str(data / "checkpoints.sqlite3")
            )
        )
    saver = resources.enter_context(open_checkpointer(configured_checkpoint))
    catalog = BaselineCatalog(baseline_root)
    service = ArchitectureService(
        LangGraphExecution(build_graph(saver, catalog)),
        catalog,
        store,
        architect_id="codex-cloud-architect",
        github_required=True,
        require_baseline_topology=True,
        require_priceable_designs=True,
    )
    return service, resources


def create_server(service):
    server = MCPServer(
        "Cloud Architecture Agent",
        instructions=(
            "Usa el contexto del catálogo que entregue el backend o, si no existe, "
            "consulta primero consultar_catalogo_baselines. Construye la propuesta "
            "solo con módulos y perfiles del catálogo que respalden cada recurso. "
            "Respeta sus límites y registra los requisitos sin cobertura en open_questions. "
            "Nunca inventes aprobación, precios, commits o recursos. "
            "No generes Terraform. Presenta la revisión al arquitecto y llama "
            "registrar_decision_arquitecto únicamente después de su decisión explícita."
        ),
    )

    def call(method, *args):
        try:
            return method(*args)
        except ValueError as error:
            raise ToolError(str(error)) from error

    @server.tool()
    def consultar_catalogo_baselines() -> list[dict]:
        """Lista módulos reales, tipos de recursos, perfiles, límites y aprobación."""
        return call(service.catalog_modules)

    @server.tool()
    def leer_entrega_agente_2(entrega: dict[str, Any]) -> dict:
        """Valida el contrato; checkout, issue y bytes se comprueban después."""
        return call(service.read_project_handoff, entrega)

    @server.tool()
    def vincular_repositorio_proyecto(
        expediente_id: str, repositorio_local: str
    ) -> dict:
        """Valida remoto, commit y rutas del checkout que Codex localizó o clonó."""
        return call(service.bind_project_repository, expediente_id, repositorio_local)

    @server.tool()
    def validar_issue_arquitectura(
        expediente_id: str, issue_snapshot: dict[str, Any]
    ) -> dict:
        """Valida el snapshot GitHub recuperado por Codex; no aprueba la arquitectura."""
        return call(service.validate_architecture_issue, expediente_id, issue_snapshot)

    @server.tool()
    def validar_evidencias_proyecto(expediente_id: str) -> dict:
        """Lee y verifica las evidencias desde el merge commit; no usa el árbol mutable."""
        return call(service.validate_project_evidence, expediente_id)

    @server.tool()
    def entregar_a_finops(
        expediente_id: str, repositorio: str, issue: int, asignado: str = ""
    ) -> dict:
        """Integra la arquitectura aprobada en main por PR, cierra el issue de
        arquitectura y crea el issue de FinOps. Es reanudable e idempotente."""
        return call(
            service.deliver_to_finops, expediente_id, repositorio, issue, asignado
        )

    @server.tool()
    def observar_issue_finops(expediente_id: str) -> dict:
        """Snapshot exacto del issue de FinOps en GitHub para validar_issue_finops."""
        return call(service.finops_issue_snapshot, expediente_id)

    @server.tool()
    def consultar_entrega_finops(expediente_id: str) -> dict:
        """Estado del handoff de GitHub hacia FinOps de la revisión actual."""
        return call(service.finops_github_handoff, expediente_id)

    @server.tool()
    def completar_consumo_arquitectura(expediente_id: str) -> dict:
        """Completa el consumo faltante de una revisión aprobada y la entrega a FinOps."""
        return call(service.complete_blocked_for_finops, expediente_id)

    @server.tool()
    def reabrir_arquitectura_bloqueada(expediente_id: str) -> dict:
        """Devuelve a corrección una revisión aprobada que FinOps no puede costear."""
        return call(service.reopen_blocked_for_finops, expediente_id)

    @server.tool()
    def publicar_arquitectura_local(expediente_id: str) -> dict:
        """Publica la revisión aprobada bajo docs/03-architecture sin hacer commit."""
        return call(service.publish_to_project, expediente_id)

    @server.tool()
    def preparar_publicacion_github(expediente_id: str) -> dict:
        """Prepara archivos, rama y PR para que Codex invoque GitHub MCP."""
        return call(service.prepare_github_publication, expediente_id)

    @server.tool()
    def registrar_pull_request_github(
        expediente_id: str, recibo: dict[str, Any]
    ) -> dict:
        """Registra el commit y PR creados externamente por Codex mediante GitHub MCP."""
        return call(service.register_github_pull_request, expediente_id, recibo)

    @server.tool()
    def registrar_aprobacion_pr_github(
        expediente_id: str, recibo: dict[str, Any]
    ) -> dict:
        """Registra aprobación y merge del PR y libera el handoff vigente."""
        return call(service.register_github_approval, expediente_id, recibo)

    @server.tool()
    def preparar_issue_finops(expediente_id: str, responsable_github: str) -> dict:
        """Prepara el issue FinOps después de la aprobación y merge de Arquitectura."""
        return call(service.prepare_finops_issue, expediente_id, responsable_github)

    @server.tool()
    def registrar_issue_finops_github(
        expediente_id: str, recibo: dict[str, Any]
    ) -> dict:
        """Registra el issue FinOps creado externamente mediante GitHub MCP."""
        return call(service.register_finops_issue, expediente_id, recibo)

    @server.tool()
    def iniciar_arquitectura(
        expediente_id: str, entrada_id: str, propuesta: dict[str, Any]
    ) -> dict:
        """Valida que cada recurso tenga respaldo baseline y genera el PNG para revisión."""
        try:
            package = ArchitecturePackage.model_validate(propuesta)
        except ValueError as error:
            raise ToolError(str(error)) from None
        return call(
            service.start,
            expediente_id,
            entrada_id,
            package.model_dump(mode="json"),
        )

    @server.tool()
    def consultar_arquitectura(expediente_id: str) -> dict:
        """Lee la revisión y decisión pendiente de un diseño persistido."""
        return call(service.get, expediente_id)

    @server.tool()
    def consultar_historial_arquitectura(expediente_id: str) -> dict:
        """Consulta revisiones, correcciones, aprobaciones y handoffs inmutables."""
        return call(service.history, expediente_id)

    @server.tool()
    def consultar_metricas_arquitectura(expediente_id: str) -> dict:
        """Consulta Lead Time, Process Time, esperas, retrabajo y handoffs."""
        return call(service.metrics, expediente_id)

    @server.tool()
    def obtener_handoff_finops(expediente_id: str, revision: int) -> dict[str, Any]:
        """Entrega a Codex el contrato económico aprobado de la revisión vigente."""
        return call(service.get_finops_handoff, expediente_id, revision)

    @server.tool()
    def registrar_aceptacion_handoff_finops(
        expediente_id: str, recibo: dict[str, Any]
    ) -> dict[str, Any]:
        """Registra el recibo tipado devuelto por el MCP de FinOps vía Codex."""
        return call(service.accept_finops_handoff, expediente_id, recibo)

    @server.tool()
    def solicitar_correccion_finops(
        expediente_id: str, solicitud: dict[str, Any]
    ) -> dict:
        """Reabre una entrega exacta mediante una solicitud estructurada de FinOps."""
        return call(service.request_finops_correction, expediente_id, solicitud)

    @server.tool()
    def aplicar_correccion_finops(
        expediente_id: str, solicitud_id: str, propuesta: dict[str, Any]
    ) -> dict:
        """Crea una revisión nueva vinculada a la corrección de FinOps."""
        return call(
            service.revise_from_finops,
            expediente_id,
            solicitud_id,
            propuesta,
        )

    @server.tool()
    def corregir_arquitectura(
        expediente_id: str, revision: int, propuesta: dict[str, Any]
    ) -> dict:
        """Crea una nueva revisión después de cambios solicitados."""
        return call(service.replace, expediente_id, revision, propuesta)

    @server.tool()
    def revisar_arquitectura(
        expediente_id: str,
        revision: int,
        artifact_sha256: str,
        decision: str,
        comentarios: str = "",
    ) -> dict:
        """Registra approve o revise para la revisión y SHA-256 exactos."""
        return call(
            service.review,
            expediente_id,
            revision,
            artifact_sha256,
            decision,
            comentarios,
        )

    @server.tool()
    def registrar_decision_arquitecto(
        expediente_id: str, recibo: dict[str, Any]
    ) -> dict:
        """Registra la confirmación humana tipada para la revisión y SHA exactos."""
        return call(service.record_architect_decision, expediente_id, recibo)

    return server


def main():
    service, resources = create_service()
    try:
        create_server(service).run(transport="stdio")
    finally:
        resources.close()


if __name__ == "__main__":
    main()
