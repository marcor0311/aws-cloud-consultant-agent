"""Serve the operations dashboard and the offline rehearsal on the same localhost origin."""

import argparse
import io
import json
import logging
import os
import time
import zipfile
from contextlib import ExitStack, contextmanager
from datetime import date as date_type
from pathlib import Path
from queue import SimpleQueue
from tempfile import mkdtemp
from threading import Lock, Thread
from urllib.parse import quote

import httpx
import uvicorn
from anyio.from_thread import start_blocking_portal
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import FileResponse, RedirectResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StrictBool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.bootstrap import create_runtime
from app.clients.repository import ClientRepository
from app.core.config import PROJECT_DIR, load_environment, project_path
from app.demos.dashboard_flow import DashboardFlow, draft_rehearsal
from app.demos.dashboard_live import LiveDashboardFlow
from app.demos.workflow import calendar_environment, local_server, mock_backend
from app.integrations.ai.local_schedule import LocalScheduleInterpreter
from app.persistence.checkpoints import open_checkpointer
from app.workflow.settings import WorkflowSettings


class Message(BaseModel):
    text: str = Field(min_length=1, max_length=10000)
    revision: int | None = None


class Vote(BaseModel):
    member: str = Field(min_length=1, max_length=40)
    approve: StrictBool


def dashboard(flow):
    app = FastAPI(docs_url=None, redoc_url=None, openapi_url=None)
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=["127.0.0.1"])
    lock = Lock()

    @app.get("/")
    def index():
        return RedirectResponse("/operacion-agentes/")

    @app.get("/rehearsal/state")
    def state(response: Response):
        response.headers["Cache-Control"] = "no-store"
        with lock:
            return flow.snapshot()

    def check_origin(request):
        if request.headers.get("origin") != str(request.base_url).rstrip("/"):
            raise HTTPException(403, "Abre el ensayo desde el dashboard local.")

    def stream_chat(message):
        events = SimpleQueue()

        def emit(title, status, detail=""):
            events.put(
                {"type": "activity", "title": title, "status": status, "detail": detail}
            )

        def run():
            try:
                with lock:
                    state = flow.send(message.text, message.revision, activity=emit)
                events.put({"type": "result", "state": state})
            except ValueError as error:
                events.put({"type": "error", "detail": str(error)})
            except Exception:
                logging.getLogger(__name__).exception("Dashboard activity failed")
                events.put(
                    {
                        "type": "error",
                        "detail": "No se pudo completar la operación del agente.",
                    }
                )
            finally:
                events.put(None)

        def chunks():
            Thread(target=run, daemon=True).start()
            while (event := events.get()) is not None:
                yield json.dumps(event, ensure_ascii=False) + "\n"

        return StreamingResponse(
            chunks(),
            media_type="application/x-ndjson",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )

    @app.post("/rehearsal/chat")
    def chat(message: Message, request: Request, response: Response):
        response.headers["Cache-Control"] = "no-store"
        check_origin(request)
        if not message.text.strip():
            raise HTTPException(422, "Escribe un mensaje.")
        if (
            isinstance(flow, LiveDashboardFlow)
            and request.headers.get("accept") == "application/x-ndjson"
        ):
            return stream_chat(message)
        with lock:
            try:
                if isinstance(flow, LiveDashboardFlow):
                    return flow.send(message.text, message.revision)
                return flow.send(message.text)
            except ValueError as error:
                raise HTTPException(409, str(error)) from None

    class Transcript(BaseModel):
        text: str = Field(min_length=1, max_length=100000)

    @app.post("/rehearsal/transcript")
    def transcript(message: Transcript, request: Request, response: Response):
        response.headers["Cache-Control"] = "no-store"
        check_origin(request)
        if not isinstance(flow, LiveDashboardFlow):
            raise HTTPException(404, "La simulación está disponible en modo en vivo.")
        with lock:
            try:
                return flow.simulate_meeting(message.text)
            except ValueError as error:
                raise HTTPException(409, str(error)) from None

    class Project(BaseModel):
        name: str = Field(default="", max_length=80)
        company: str = Field(default="", max_length=80)

    def live_only():
        if not isinstance(flow, LiveDashboardFlow):
            raise HTTPException(404, "Los proyectos están disponibles en modo en vivo.")

    def guarded(action, *args):
        with lock:
            try:
                return action(*args)
            except ValueError as error:
                raise HTTPException(409, str(error)) from None

    @app.post("/rehearsal/chatgpt/login")
    def chatgpt_login(request: Request):
        check_origin(request)
        live_only()
        return guarded(flow.chatgpt_login)

    @app.post("/rehearsal/chatgpt/logout")
    def chatgpt_logout(request: Request):
        check_origin(request)
        live_only()
        return guarded(flow.chatgpt_logout)

    @app.post("/rehearsal/generate")
    def generate(request: Request):
        check_origin(request)
        live_only()
        return guarded(flow.generate_documents)

    @app.post("/rehearsal/projects")
    def create_project(body: Project, request: Request):
        check_origin(request)
        live_only()
        return guarded(flow.create_project, body.name, body.company)

    @app.put("/rehearsal/projects/{project_id}")
    def rename_project(project_id: str, body: Project, request: Request):
        check_origin(request)
        live_only()
        return guarded(flow.rename_project, project_id, body.name, body.company)

    @app.post("/rehearsal/projects/{project_id}/select")
    def select_project(project_id: str, request: Request):
        check_origin(request)
        live_only()
        return guarded(flow.select_project, project_id)

    @app.post("/rehearsal/vote")
    def vote(message: Vote, request: Request, response: Response):
        response.headers["Cache-Control"] = "no-store"
        check_origin(request)
        with lock:
            try:
                return flow.vote(message.member, message.approve)
            except ValueError as error:
                raise HTTPException(409, str(error)) from None

    if isinstance(flow, LiveDashboardFlow):

        def architecture_png(case_id, revision, files):
            if "architecture.png" in files:
                return files["architecture.png"]
            if "architecture.aws-dac.yaml" not in files:
                return None
            return flow.architecture_diagram(case_id, revision)

        @app.get("/rehearsal/architecture/{case_id}/revisions/{revision}/documents.zip")
        def architecture_zip(case_id: str, revision: int):
            with lock:
                files = flow.architecture_documents(case_id, revision)
            if not files:
                raise HTTPException(404, "Entregables de arquitectura no disponibles.")
            try:
                png = architecture_png(case_id, revision, files)
            except (RuntimeError, OSError):
                logging.getLogger(__name__).exception("Architecture PNG unavailable")
                png = None
            buffer = io.BytesIO()
            with zipfile.ZipFile(
                buffer, "w", compression=zipfile.ZIP_DEFLATED
            ) as archive:
                for name, contents in files.items():
                    archive.writestr(name, contents)
                if png is not None and "architecture.png" not in files:
                    archive.writestr("architecture.png", png)
            return Response(
                buffer.getvalue(),
                media_type="application/zip",
                headers={
                    "Content-Disposition": f'attachment; filename="arquitectura-v{revision:03d}.zip"',
                    "Cache-Control": "no-store",
                },
            )

        @app.get(
            "/rehearsal/architecture/{case_id}/revisions/{revision}/documents/{name:path}"
        )
        def architecture_document(
            case_id: str, revision: int, name: str, download: bool = False
        ):
            with lock:
                files = flow.architecture_documents(case_id, revision)
            media_type = "text/plain"
            contents = files.get(name)
            if name == "architecture.png":
                media_type = "image/png"
                try:
                    contents = architecture_png(case_id, revision, files)
                except (RuntimeError, OSError) as error:
                    logging.getLogger(__name__).exception(
                        "Architecture PNG unavailable"
                    )
                    raise HTTPException(
                        503, "No se pudo generar el diagrama AWS en PNG."
                    ) from error
            if contents is None:
                raise HTTPException(404, "Entregable de arquitectura no disponible.")
            disposition = "attachment" if download else "inline"
            return Response(
                contents,
                media_type=media_type,
                headers={
                    "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(Path(name).name)}",
                    "Cache-Control": "no-store",
                    "X-Content-Type-Options": "nosniff",
                },
            )

        @app.post("/rehearsal/architecture/{case_id}/retry")
        def architecture_retry(case_id: str, request: Request):
            check_origin(request)
            return guarded(flow.retry_architecture, case_id)

        @app.post("/rehearsal/architecture/{case_id}/handoff")
        def architecture_handoff(case_id: str, request: Request):
            check_origin(request)
            return guarded(flow.architecture_handoff, case_id)

        @app.post("/rehearsal/architecture/decision")
        def architecture_decision(message: Vote, request: Request, response: Response):
            response.headers["Cache-Control"] = "no-store"
            check_origin(request)
            with lock:
                try:
                    return flow.architecture_decision(message.approve)
                except ValueError as error:
                    raise HTTPException(409, str(error)) from None

        FINOPS_TYPES = {
            ".json": "application/json",
            ".csv": "text/csv",
            ".pdf": "application/pdf",
            ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            ".tf": "text/plain",
        }

        def stage_routes(stage, label, documents):
            @app.get(
                f"/rehearsal/{stage}/{{case_id}}/revisions/{{revision}}/documents.zip"
            )
            def stage_zip(case_id: str, revision: int):
                with lock:
                    files = documents(case_id, revision)
                if not files:
                    raise HTTPException(404, f"Entregables de {label} no disponibles.")
                buffer = io.BytesIO()
                with zipfile.ZipFile(
                    buffer, "w", compression=zipfile.ZIP_DEFLATED
                ) as archive:
                    for name, contents in files.items():
                        archive.writestr(name, contents)
                return Response(
                    buffer.getvalue(),
                    media_type="application/zip",
                    headers={
                        "Content-Disposition": f'attachment; filename="{stage}-v{revision:03d}.zip"',
                        "Cache-Control": "no-store",
                    },
                )

            @app.get(
                f"/rehearsal/{stage}/{{case_id}}/revisions/{{revision}}/documents/{{name:path}}"
            )
            def stage_document(
                case_id: str, revision: int, name: str, download: bool = False
            ):
                with lock:
                    contents = documents(case_id, revision).get(name)
                if contents is None:
                    raise HTTPException(404, f"Entregable de {label} no disponible.")
                disposition = "attachment" if download else "inline"
                return Response(
                    contents,
                    media_type=FINOPS_TYPES.get(Path(name).suffix, "text/plain"),
                    headers={
                        "Content-Disposition": f"{disposition}; filename*=UTF-8''{quote(Path(name).name)}",
                        "Cache-Control": "no-store",
                        "X-Content-Type-Options": "nosniff",
                    },
                )

            def decide(message: Vote, request: Request, response: Response):
                response.headers["Cache-Control"] = "no-store"
                check_origin(request)
                with lock:
                    try:
                        return getattr(flow, f"{stage}_decision")(message.approve)
                    except ValueError as error:
                        raise HTTPException(409, str(error)) from None

            def retry(case_id: str, request: Request):
                check_origin(request)
                return guarded(getattr(flow, f"retry_{stage}"), case_id)

            app.post(f"/rehearsal/{stage}/decision")(decide)
            app.post(f"/rehearsal/{stage}/{{case_id}}/retry")(retry)

        stage_routes("finops", "FinOps", flow.finops_documents)
        stage_routes("engineering", "ingeniería", flow.engineering_documents)
        stage_routes("report", "informe", flow.report_documents)

        class PresentationForm(BaseModel):
            date: date_type
            audience: str = Field(min_length=1, max_length=160)

        @app.post("/rehearsal/report/presentation")
        def report_presentation(message: PresentationForm, request: Request):
            check_origin(request)
            return guarded(
                flow.report_presentation, message.date, message.audience.strip()
            )

        @app.get("/rehearsal/documents.zip")
        def documents_zip():
            with lock:
                files = flow.documents()
            if not files:
                raise HTTPException(404, "Todavía no hay documentos.")
            buffer = io.BytesIO()
            with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as archive:
                for file in files:
                    if Path(file["path"]).is_file():
                        archive.write(file["path"], file["name"])
                    else:
                        with lock:
                            data = flow.document_bytes(file["name"])
                        if data is not None:
                            archive.writestr(file["name"], data)
            name = flow.archive_name()
            return Response(
                buffer.getvalue(),
                media_type="application/zip",
                headers={
                    "Content-Disposition": f'attachment; filename="{name}"',
                    "Cache-Control": "no-store",
                },
            )

        @app.get("/rehearsal/documents/{name}")
        def document(name: str, download: bool = False):
            with lock:
                file = flow.document(name)
            if not file:
                raise HTTPException(404, "Documento no disponible.")
            disposition = "attachment" if download else "inline"
            if not Path(file["path"]).is_file():
                with lock:
                    data = flow.document_bytes(name)
                if data is None:
                    raise HTTPException(404, "Documento no disponible.")
                return Response(
                    data,
                    media_type=file["media_type"],
                    headers={
                        "Content-Disposition": f'{disposition}; filename="{file["name"]}"',
                        "Cache-Control": "no-store",
                    },
                )
            # Inline for the preview; attachment when the user downloads it.
            return FileResponse(
                file["path"],
                media_type=file["media_type"],
                filename=file["name"],
                content_disposition_type="attachment" if download else "inline",
                headers={"Cache-Control": "no-store"},
            )

    @app.middleware("http")
    async def revalidate_static(request, call_next):
        # The demo page is edited live: always revalidate JS, CSS and HTML.
        response = await call_next(request)
        response.headers.setdefault("Cache-Control", "no-cache")
        return response

    app.mount("/", StaticFiles(directory=PROJECT_DIR / "frontend", html=True))
    return app


@contextmanager
def rehearsal(directory, *, now=None):
    settings = WorkflowSettings(
        database_url=f"sqlite:///{directory / 'workflow.sqlite3'}",
        checkpoint_url=str(directory / "checkpoints.sqlite3"),
        enabled=True,
        manager_id="stuart",
        mode="mock",
        mock_dir=directory,
        pubsub_topic="projects/mock/topics/meet",
    )
    runtime = create_runtime(settings, drafter=draft_rehearsal)
    try:
        registry = ClientRepository(directory / "clients.sqlite3")
        mailbox = directory / "mock-mailbox.json"
        with (
            local_server(mock_backend(runtime, registry, mailbox)) as url,
            open_checkpointer(settings.checkpoint_url) as saver,
            start_blocking_portal() as portal,
            ExitStack() as sessions,
        ):
            runtime.mock_clock.move_to(time.time() if now is None else now)
            env = calendar_environment(runtime, url, mailbox)
            env["CLOUD_CONSULTANT_SECRETS_DIR"] = str(directory / "demo-secrets")
            yield dashboard(
                DashboardFlow(runtime, registry, mailbox, saver, portal, sessions, env)
            )
    finally:
        runtime.close()


@contextmanager
def live_dashboard(case_id, reset=False):
    load_environment()
    settings = WorkflowSettings.from_environment()
    if (
        settings.mode != "live"
        or not settings.enabled
        or not settings.database_url.startswith("postgresql+")
    ):
        raise ValueError(
            "Operación en vivo requiere WORKFLOW_MODE=live, WORKFLOW_ENABLED=1 y PostgreSQL."
        )
    if not settings.checkpoint_url.startswith("postgresql://"):
        raise ValueError("Operación en vivo requiere checkpoints en PostgreSQL.")
    with ExitStack() as resources:
        runtime = create_runtime(settings)
        resources.callback(runtime.close)
        start_worker(resources)
        saver = resources.enter_context(open_checkpointer(settings.checkpoint_url))
        portal = resources.enter_context(start_blocking_portal())
        allowed = {
            "PATH",
            "LANG",
            "TMPDIR",
            "SYSTEMROOT",
            "CLOUD_CONSULTANT_SECRETS_DIR",
            "CALENDAR_ACCESS_URL",
            "CALENDAR_ACCESS_SERVICE_KEY",
            "CALENDAR_ACCESS_ORIGIN_ID",
            "GOOGLE_CALENDAR_ID",
            "GOOGLE_ACCOUNT_EMAIL",
            "GOOGLE_OAUTH_CLIENT_FILE",
            "GOOGLE_OAUTH_TOKEN_FILE",
        }
        env = {key: os.environ[key] for key in allowed if key in os.environ}
        env.update(CALENDAR_ASSISTANT_MODE="live", WORKFLOW_ENABLED="1")
        client = resources.enter_context(httpx.Client(timeout=30, trust_env=False))
        interpreter = LocalScheduleInterpreter(
            client, os.getenv("DASHBOARD_OLLAMA_MODEL", "qwen3:4b")
        )
        interpreter.warm_up()
        flow = LiveDashboardFlow(
            runtime, saver, portal, resources, env, interpreter, case_id, reset
        )
        flow.demo_client = demo_client()
        yield dashboard(flow)


def start_worker(resources):
    """The document worker runs with the dashboard and stops with it."""
    import subprocess
    import sys

    # The worker exits on its own if the dashboard dies without a clean shutdown.
    watchdog = (
        "import os, runpy, threading, time\n"
        "parent = os.getppid()\n"
        "def watch():\n"
        "    while os.getppid() == parent:\n"
        "        time.sleep(1)\n"
        "    os._exit(0)\n"
        "threading.Thread(target=watch, daemon=True).start()\n"
        "runpy.run_module('app.worker', run_name='__main__')\n"
    )
    worker = subprocess.Popen(
        [sys.executable, "-c", watchdog], cwd=Path(__file__).resolve().parents[2]
    )

    def stop():
        worker.terminate()
        try:
            worker.wait(timeout=10)
        except subprocess.TimeoutExpired:
            worker.kill()

    resources.callback(stop)


def demo_client():
    """Registered client the presenter types during the live demo, if configured."""
    code = os.getenv("DASHBOARD_DEMO_CLIENT_CODE", "").strip()
    if not code:
        return None
    registry = ClientRepository(
        project_path(os.getenv("CALENDAR_ACCESS_DB", "data/calendar-access.sqlite3"))
    )
    client = registry.lookup_code(code)
    if client is None or not client.enabled:
        raise ValueError(f"El cliente de demostración {code} no está registrado.")
    return {"code": client.client_code, "email": client.company_email}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument(
        "--offline",
        action="store_true",
        help="Ejecutar el ensayo con proveedores ficticios.",
    )
    parser.add_argument("--case", help="Retomar un expediente en vivo ya registrado.")
    parser.add_argument(
        "--reset",
        action="store_true",
        help="Empezar una demo nueva en vez de retomarla.",
    )
    args = parser.parse_args()
    if args.offline and args.case:
        parser.error("--case está disponible en modo en vivo.")
    server = (
        rehearsal(Path(mkdtemp(prefix="consultant-dashboard-")))
        if args.offline
        else live_dashboard(args.case, args.reset)
    )
    with server as app:
        uvicorn.run(app, host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
