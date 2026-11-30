"""Serve the operations dashboard and the offline rehearsal on the same localhost origin."""

import argparse
import time
from contextlib import ExitStack, contextmanager
from pathlib import Path
from tempfile import mkdtemp
from threading import Lock

import uvicorn
from anyio.from_thread import start_blocking_portal
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.responses import RedirectResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field, StrictBool
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.bootstrap import create_runtime
from app.clients.repository import ClientRepository
from app.core.config import PROJECT_DIR
from app.demos.dashboard_flow import DashboardFlow, draft_rehearsal
from app.demos.workflow import calendar_environment, local_server, mock_backend
from app.persistence.checkpoints import open_checkpointer
from app.workflow.settings import WorkflowSettings


class Message(BaseModel):
    text: str = Field(min_length=1, max_length=10000)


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

    @app.post("/rehearsal/chat")
    def chat(message: Message, request: Request, response: Response):
        response.headers["Cache-Control"] = "no-store"
        check_origin(request)
        if not message.text.strip():
            raise HTTPException(422, "Escribe un mensaje.")
        with lock:
            try:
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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--port", type=int, default=8765)
    args = parser.parse_args()
    directory = Path(mkdtemp(prefix="consultant-dashboard-"))
    with rehearsal(directory) as app:
        uvicorn.run(app, host="127.0.0.1", port=args.port)


if __name__ == "__main__":
    main()
