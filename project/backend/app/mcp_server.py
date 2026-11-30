"""Private preparation MCP over STDIO or bearer-protected local HTTP."""

import argparse
import os
from typing import Any

from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from app.architecture.models import ArchitecturePackage
from app.bootstrap import create_runtime
from app.core.config import PROJECT_DIR, load_environment
from app.integrations.errors import ProviderError
from app.integrations.opening_documents import OpeningDocuments
from app.persistence.workflow import Busy
from app.preparation.deliveries import PreparationDeliveries
from app.preparation.models import ExecutivePackage
from app.preparation.processing import DOCUMENT_CONTRACTS
from app.project_opening.models import ApprovedFile
from app.workflow.settings import WorkflowSettings


def create_server(service, runtime=None):
    server = MCPServer(
        "Agente de preparación",
        instructions=(
            "Cuando Stuart escriba /prepare, usa prepare; solo consulta, nunca inicia generación. "
            "Distingue queued, processing, blocked y awaiting_review según el resultado real. "
            "No digas que sigue procesando una tarea fallida ni autorices inferencia por consultar. "
            "Para trabajar con Stuart, invoca primero agente_preparacion sin proyecto: "
            "muestra los proyectos y pregunta cuál quiere trabajar. Los borradores ya "
            "los prepara el agente antes de que Stuart llegue. Al elegir proyecto, "
            "presenta el resumen y la presentación, y ofrece mejorarlos. "
            "El procesador actual genera cinco archivos corporativos: resumen de reunión PDF, ficha "
            "de proyecto PDF, presentación HTML/PDF y transcripción íntegra PDF. Devuelve estado, "
            "identificador, revisión, carpeta y nombres/rutas para abrirlos. "
            "No añade preguntas de descubrimiento, comparaciones ni guion. "
            "Guarda comentarios o cambios explícitos mediante las herramientas. "
            "Solo aprobar la revisión exacta tras una decisión expresa de Stuart; "
            "leer documentos o recibir Slack no constituye aprobación."
        ),
    )

    def call(method, *args, **kwargs):
        try:
            return method(*args, **kwargs)
        except OSError:
            raise ToolError("No se pudo leer o exportar el archivo local.") from None
        except (ValueError, ProviderError, Busy) as error:
            raise ToolError(str(error)) from error

    def registrar_archivos_presentacion(
        expediente_id: str,
        revision: int,
        archivos: list[dict[str, str]],
        directorio: str = "",
    ) -> dict:
        """Vincula los cinco archivos locales antes de aprobar su presentación, sin aprobarlos."""
        call(service._owned, expediente_id)
        files = [ApprovedFile.model_validate(file) for file in archivos]
        documents = OpeningDocuments(
            directorio or PROJECT_DIR.parent / "insumos temporales de agente 1",
            PROJECT_DIR / "agents/2. meeting assistant/templates/architecture.md",
            service.store,
        )
        call(documents.validate, files)
        return call(
            PreparationDeliveries(service.store).stage,
            expediente_id,
            revision,
            archivos,
            source_directory=str(documents.source_dir),
        )

    @server.tool()
    def exportar_paquete_aprobado(
        expediente_id: str, revision: int, directorio: str = ""
    ) -> dict:
        """Devuelve el conjunto aprobado de su versión; conserva los manifiestos anteriores."""
        call(service._owned, expediente_id)
        current = call(service.get, expediente_id)["state"]
        if current.get("deliverable_contract") in DOCUMENT_CONTRACTS:
            if (
                current.get("status") != "ready_for_stage_2"
                or current.get("revision") != revision
            ):
                raise ToolError(
                    "Primero aprobar la revisión vigente del conjunto documental."
                )
            if runtime:
                return call(runtime.open_preparation, expediente_id)
            return service.store.get(f"processed-files:{expediente_id}:{revision}")
        documents = OpeningDocuments(
            directorio or PROJECT_DIR.parent / "insumos temporales de agente 1",
            PROJECT_DIR / "agents/2. meeting assistant/templates/architecture.md",
            service.store,
        )
        return call(documents.export_preparation, expediente_id, revision)

    @server.tool()
    def iniciar_preparacion(
        expediente_id: str,
        evento_id: str,
        transcripcion: str,
        consulta: str,
        notas_reunion: str = "",
    ) -> dict:
        """Inicia con transcripción y notas opcionales separadas del operador; no consulta Meet."""
        if runtime:
            return call(
                runtime.submit_preparation,
                expediente_id,
                "start",
                event_id=evento_id,
                transcript=transcripcion,
                query=consulta,
                meeting_notes=notas_reunion,
            )
        return call(
            service.start,
            expediente_id,
            evento_id,
            transcripcion,
            consulta,
            meeting_notes=notas_reunion,
        )

    @server.tool()
    def consultar_preparacion(expediente_id: str) -> dict:
        """Lee transcripción, notas de reunión y tarea pendiente del expediente."""
        if runtime and service.package_model is not ExecutivePackage:
            return call(runtime.open_preparation, expediente_id)
        return call(service.get, expediente_id)

    @server.tool()
    def guardar_borrador(expediente_id: str, borrador: str) -> dict:
        """Guarda el JSON del contrato indicado por la pausa del procesador."""
        if not borrador.strip():
            raise ToolError("El borrador no puede estar vacío.")
        return call(service.resume, expediente_id, "draft_with_chatgpt", borrador)

    def guardar_guion_revisado(expediente_id: str, revision: int, guion: str) -> dict:
        """Tras ajustes solicitados al guion: guarda una nueva revisión, sin aprobarla."""
        if not guion.strip():
            raise ToolError("El guion no puede estar vacío.")
        return call(
            service.resume, expediente_id, "revise_speaker_notes", guion, revision
        )

    if service is not None and service.package_model is ExecutivePackage:
        server.tool()(registrar_archivos_presentacion)
        server.tool()(guardar_guion_revisado)

        if runtime and runtime.settings.mode == "mock":

            @server.tool()
            def generar_archivos_presentacion(
                expediente_id: str, revision: int
            ) -> dict:
                """Exporta y registra los archivos de la revisión pendiente del ensayo."""
                from app.integrations.insumos_export import export_insumos
                from app.preparation.processing import ProcessedMeeting

                state = call(service.get, expediente_id)["state"]
                if (
                    state["status"] != "awaiting_review"
                    or state["revision"] != revision
                    or state["package"].get("speaker_notes")
                ):
                    raise ToolError(
                        "Seleccionar la revisión de presentación pendiente."
                    )
                package = ExecutivePackage.model_validate(state["package"])
                project = next(
                    (
                        project
                        for project in service.store.project_list(service.manager_id)
                        if project["case_id"] == expediente_id
                        and project["is_fictitious"]
                    ),
                    None,
                )
                if project is None:
                    raise ToolError("El expediente debe pertenecer al ensayo.")
                needs = [item.text for item in package.needs]
                scope = "\n".join(needs) or "Por confirmar"
                content = ProcessedMeeting(
                    title=project["title"],
                    summary=package.summary,
                    objective=scope,
                    scope=scope,
                    needs=needs,
                    requirements=[item.text for item in package.requirements],
                    integrations=[],
                    restrictions=[],
                    budget=package.budget.text,
                    timeline=package.timeline.text,
                    risks=[item.text for item in package.risks],
                    decisions=[],
                    presentation=package.presentation,
                )
                directory = (
                    runtime.settings.mock_dir
                    / "presentation"
                    / expediente_id
                    / f"v{revision}"
                )
                existing = service.store.get(
                    f"presentation-files:{expediente_id}:{revision}"
                )
                if existing:
                    return registrar_archivos_presentacion(
                        expediente_id, revision, existing["files"], str(directory)
                    )
                transcript, insumos = content.corporate_insumos(
                    expediente_id, state["transcript"], is_synthetic=True
                )
                manifest = call(
                    export_insumos,
                    transcript,
                    insumos,
                    directory,
                    transcript_text=state["transcript"],
                    include_sources=False,
                )
                return registrar_archivos_presentacion(
                    expediente_id,
                    revision,
                    [
                        {"name": filename, "sha256": digest}
                        for filename, digest in manifest["files"].items()
                    ],
                    str(directory),
                )

    @server.tool()
    def revisar_preparacion(
        expediente_id: str, decision: str, comentarios: str = "", revision: int = 0
    ) -> dict:
        """Aprueba o solicita cambios sobre la revisión vigente de los documentos."""
        if decision not in {"approve", "revise"}:
            raise ToolError("Usar approve o revise.")
        if decision == "revise" and not comentarios.strip():
            raise ToolError("Indicar los ajustes solicitados.")
        if runtime:
            if decision == "revise":
                return call(
                    runtime.submit_preparation,
                    expediente_id,
                    "review",
                    revision=revision,
                    decision=decision,
                    feedback=comentarios,
                )
            result = call(
                service.review, expediente_id, revision, decision, comentarios
            )
            if service.package_model is not ExecutivePackage:
                return call(runtime.open_preparation, expediente_id)
            return result
        return call(service.review, expediente_id, revision, decision, comentarios)

    @server.tool()
    def consultar_tiempos(expediente_id: str) -> dict:
        """Consulta tiempos parciales medidos; los no instrumentados aparecen nulos."""
        return call(service.metrics, expediente_id)

    if runtime:

        @server.tool(annotations={"readOnlyHint": True})
        def prepare(proyecto_id: str = "") -> dict:
            """/prepare: consulta progreso o entrega documentos listos para revisar y pulir."""
            return call(runtime.open_preparation, proyecto_id)

        @server.tool()
        def consultar_catalogo_baselines() -> list[dict]:
            """Lista módulos Terraform reales, perfiles y estado de aprobación; no genera IaC."""
            return call(runtime.architecture.catalog_modules)

        @server.tool()
        def leer_entrega_agente_2(entrega: dict[str, Any]) -> dict:
            """Lee insumos aprobados desde un commit del repositorio del proyecto."""
            return call(runtime.architecture.read_project_handoff, entrega)

        @server.tool()
        def vincular_repositorio_proyecto(
            expediente_id: str, repositorio_local: str
        ) -> dict:
            """Valida el checkout localizado o clonado por Codex."""
            return call(
                runtime.architecture.bind_project_repository,
                expediente_id,
                repositorio_local,
            )

        @server.tool()
        def validar_issue_arquitectura(
            expediente_id: str, issue_snapshot: dict[str, Any]
        ) -> dict:
            """Valida evidencia GitHub del encargo sin aprobar la arquitectura."""
            return call(
                runtime.architecture.validate_architecture_issue,
                expediente_id,
                issue_snapshot,
            )

        @server.tool()
        def validar_evidencias_proyecto(expediente_id: str) -> dict:
            """Verifica bytes y hashes desde el merge commit aprobado."""
            return call(runtime.architecture.validate_project_evidence, expediente_id)

        @server.tool()
        def publicar_arquitectura_local(expediente_id: str) -> dict:
            """Publica la revisión aprobada localmente sin commit ni push."""
            return call(runtime.architecture.publish_to_project, expediente_id)

        @server.tool()
        def preparar_publicacion_github(expediente_id: str) -> dict:
            """Prepara rama, archivos y PR para ejecución externa mediante GitHub MCP."""
            return call(runtime.architecture.prepare_github_publication, expediente_id)

        @server.tool()
        def registrar_pull_request_github(
            expediente_id: str, recibo: dict[str, Any]
        ) -> dict:
            """Registra el commit y PR creados por Codex mediante GitHub MCP."""
            return call(
                runtime.architecture.register_github_pull_request,
                expediente_id,
                recibo,
            )

        @server.tool()
        def registrar_aprobacion_pr_github(
            expediente_id: str, recibo: dict[str, Any]
        ) -> dict:
            """Registra la aprobación y merge exactos del PR de Arquitectura."""
            return call(
                runtime.architecture.register_github_approval,
                expediente_id,
                recibo,
            )

        @server.tool()
        def preparar_issue_finops(expediente_id: str, responsable_github: str) -> dict:
            """Prepara el issue FinOps después del merge aprobado."""
            return call(
                runtime.architecture.prepare_finops_issue,
                expediente_id,
                responsable_github,
            )

        @server.tool()
        def registrar_issue_finops_github(
            expediente_id: str, recibo: dict[str, Any]
        ) -> dict:
            """Registra el issue FinOps creado externamente por Codex."""
            return call(
                runtime.architecture.register_finops_issue,
                expediente_id,
                recibo,
            )

        @server.tool()
        def iniciar_arquitectura(
            expediente_id: str, entrada_id: str, propuesta: dict[str, Any]
        ) -> dict:
            """Valida una propuesta arquitectónica para revisión humana; no genera Terraform."""
            try:
                package = ArchitecturePackage.model_validate(propuesta)
            except ValueError as error:
                raise ToolError(str(error)) from None
            return call(
                runtime.architecture.start,
                expediente_id,
                entrada_id,
                package.model_dump(mode="json"),
            )

        @server.tool()
        def consultar_arquitectura(expediente_id: str) -> dict:
            """Consulta la revisión, documentos y decisión pendiente del diseño."""
            return call(runtime.architecture.get, expediente_id)

        @server.tool()
        def consultar_historial_arquitectura(expediente_id: str) -> dict:
            """Consulta revisiones, correcciones, aprobaciones y entregas."""
            return call(runtime.architecture.history, expediente_id)

        @server.tool()
        def consultar_metricas_arquitectura(expediente_id: str) -> dict:
            """Consulta tiempos medidos, espera, retrabajo y entregas a FinOps."""
            return call(runtime.architecture.metrics, expediente_id)

        @server.tool()
        def obtener_handoff_finops(expediente_id: str, revision: int) -> dict[str, Any]:
            """Entrega a Codex el handoff aprobado para invocar posteriormente FinOps."""
            return call(
                runtime.architecture.get_finops_handoff,
                expediente_id,
                revision,
            )

        @server.tool()
        def registrar_aceptacion_handoff_finops(
            expediente_id: str, recibo: dict[str, Any]
        ) -> dict[str, Any]:
            """Registra la aceptación tipada devuelta por FinOps mediante Codex."""
            return call(
                runtime.architecture.accept_finops_handoff,
                expediente_id,
                recibo,
            )

        @server.tool()
        def solicitar_correccion_finops(
            expediente_id: str, solicitud: dict[str, Any]
        ) -> dict:
            """Registra una solicitud estructurada de corrección de FinOps."""
            return call(
                runtime.architecture.request_finops_correction,
                expediente_id,
                solicitud,
            )

        @server.tool()
        def aplicar_correccion_finops(
            expediente_id: str,
            solicitud_id: str,
            propuesta: dict[str, Any],
        ) -> dict:
            """Crea una revisión nueva enlazada con la corrección de FinOps."""
            return call(
                runtime.architecture.revise_from_finops,
                expediente_id,
                solicitud_id,
                propuesta,
            )

        @server.tool()
        def corregir_arquitectura(
            expediente_id: str, revision: int, propuesta: dict[str, Any]
        ) -> dict:
            """Crea una revisión nueva después de cambios solicitados por el arquitecto."""
            return call(
                runtime.architecture.replace, expediente_id, revision, propuesta
            )

        @server.tool()
        def revisar_arquitectura(
            expediente_id: str,
            revision: int,
            artifact_sha256: str,
            decision: str,
            comentarios: str = "",
        ) -> dict:
            """Aprueba o devuelve la revisión y hash exactos mediante decisión humana explícita."""
            return call(
                runtime.architecture.review,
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
            """Registra la confirmación humana tipada de la revisión exacta."""
            return call(
                runtime.architecture.record_architect_decision,
                expediente_id,
                recibo,
            )

        @server.tool()
        def agente_preparacion(proyecto_id: str = "") -> dict:
            """Entrada para Stuart: pregunta por el proyecto; al elegirlo, entrega sus insumos ya preparados."""
            return call(runtime.open_preparation, proyecto_id)

        @server.tool()
        def comenzar_revision(expediente_id: str, revision: int) -> dict:
            """Cuando Stuart decide trabajar: acepta la entrega y empieza su intervalo activo."""
            return call(service.begin_review, expediente_id, revision)

        @server.tool()
        def comentar_preparacion(
            expediente_id: str, revision: int, comentario: str
        ) -> dict:
            """Guarda una idea o pregunta de Stuart, sin aprobar ni regenerar los documentos."""
            return call(service.comment, expediente_id, revision, comentario)

        @server.tool()
        def actualizar_insumos(
            expediente_id: str,
            revision: int,
            cambios: dict[str, Any],
            comentario: str = "",
        ) -> dict:
            """Guarda secciones mejoradas en la conversación como nueva revisión pendiente de aprobación."""
            result = call(
                service.update_package, expediente_id, revision, cambios, comentario
            )
            if service.package_model is not ExecutivePackage:
                return call(runtime.open_preparation, expediente_id)
            return result

        @server.tool()
        def aceptar_entrega(handoff_id: str) -> dict:
            """Registra aceptación explícita de una entrega asignada a este responsable."""
            return call(runtime.process.accept_delivery, handoff_id)

        @server.tool()
        def listar_expedientes() -> list[dict]:
            """Lista expedientes del Engagement Manager autenticado por el proceso local."""
            return runtime.owned_cases()

        @server.tool()
        def consultar_insumo(expediente_id: str, nombre: str, revision: int) -> dict:
            """Lee executive-summary.md, presentation.md o speaker-notes.md de una revisión."""
            return call(runtime.artifact, expediente_id, nombre, revision)

        @server.tool()
        def aceptar_etapa(expediente_id: str, etapa: int, issue_url: str = "") -> dict:
            """Registra aceptación de trabajo en etapas 1–6; nunca deduce PT del issue."""
            return call(runtime.process.accept_stage, expediente_id, etapa, issue_url)

        @server.tool()
        def iniciar_trabajo(
            expediente_id: str, etapa: str = "preparation", issue_url: str = ""
        ) -> dict:
            """Inicia o reanuda un intervalo humano activo; pausar cuando se deje de trabajar."""
            return call(runtime.process.start_work, expediente_id, etapa, issue_url)

        @server.tool()
        def pausar_trabajo(session_id: str) -> dict:
            """Cierra el intervalo activo del manager; reanudar con iniciar_trabajo."""
            return call(runtime.process.pause_work, session_id)

        @server.tool()
        def consultar_integraciones() -> dict:
            """Muestra disponibilidad de configuración sin devolver secretos."""
            return {
                "configuration": runtime.settings.availability(),
                "tasks": runtime.store.pending_jobs(),
            }

        @server.tool()
        def reintentar_tarea(tarea_id: str) -> dict:
            """Tras corregir configuración, reintenta un fallo; nunca un envío Slack incierto."""
            call(runtime.store.retry_job, tarea_id)
            return {"status": "pending"}

        @server.tool()
        def reanudar_preparacion(expediente_id: str) -> dict:
            """Reanuda un nodo fallido con sus entradas persistidas, sin crear otro expediente."""
            return call(runtime.submit_preparation, expediente_id, "continue")

        @server.tool()
        def consultar_proceso(expediente_id: str) -> dict:
            """Lee etapa, iteración, versión e historial del workflow de seis etapas."""
            return call(runtime.process.get, expediente_id)

        @server.tool()
        def registrar_evento_proceso(
            expediente_id: str, evento: dict[str, Any]
        ) -> dict:
            """Registra una entrega o decisión humana explícita; requiere la versión exacta.

            Consultar primero consultar_proceso. Nunca inferir aprobación de un issue,
            de una lectura o de una respuesta del modelo. El worker aplica el evento.
            """
            from app.workflow.schemas import ProcessEvent

            try:
                payload = ProcessEvent.model_validate(evento).model_dump()
            except ValueError:
                raise ToolError(
                    "Evento de proceso inválido; revisar su contrato."
                ) from None
            return call(runtime.process.submit, expediente_id, payload)

    return server


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--transport", choices=("stdio", "streamable-http"), default="stdio"
    )
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8769)
    args = parser.parse_args()
    load_environment()
    if args.transport == "streamable-http":
        token = os.getenv("PREPARATION_MCP_BEARER_TOKEN", "")
        if len(token) < 32:
            parser.error(
                "PREPARATION_MCP_BEARER_TOKEN requiere al menos 32 caracteres."
            )
    runtime = create_runtime(WorkflowSettings.from_environment())
    try:
        server = create_server(runtime.service, runtime)
        if args.transport == "stdio":
            server.run(transport="stdio")
        else:
            import uvicorn

            from app.integrations.mcp_http import BearerProtectedMCP

            app = BearerProtectedMCP(
                server.streamable_http_app(
                    host=args.host, stateless_http=True, json_response=True
                ),
                token,
            )
            uvicorn.run(app, host=args.host, port=args.port)
    finally:
        runtime.close()


if __name__ == "__main__":
    main()
