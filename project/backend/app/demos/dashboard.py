"""Serve the operations dashboard and the offline rehearsal on the same localhost origin."""

import argparse
import json
import logging
import os
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path
from queue import SimpleQueue
from tempfile import mkdtemp
from threading import Lock, Thread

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

        @app.get("/rehearsal/documents/{name}")
        def document(name: str):
            with lock:
                file = flow.document(name)
            if not file:
                raise HTTPException(404, "Documento no disponible.")
            return FileResponse(
                file["path"],
                media_type=file["media_type"],
                filename=file["name"],
                headers={"Cache-Control": "no-store"},
            )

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
def live_dashboard(case_id):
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
            client, os.getenv("DASHBOARD_OLLAMA_MODEL", "qwen3:1.7b-q4_K_M")
        )
        interpreter.warm_up()
        flow = LiveDashboardFlow(
            runtime, saver, portal, resources, env, interpreter, case_id
        )
        flow.demo_client = demo_client()
        yield dashboard(flow)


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
    args = parser.parse_args()
    if args.offline and args.case:
        parser.error("--case está disponible en modo en vivo.")
    server = (
        rehearsal(Path(mkdtemp(prefix="consultant-dashboard-")))
        if args.offline
        else live_dashboard(args.case)
    )
    with server as app:
        uvicorn.run(app, host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
