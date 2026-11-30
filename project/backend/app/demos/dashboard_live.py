"""Local operator dashboard over the real scheduling and document workflow."""

import os
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

from mcp.client import Client

from app.architecture.codex_runner import CodexArchitect
from app.architecture.mcp_server import create_server as architecture_server
from app.architecture.mcp_server import create_service as architecture_service
from app.architecture.models import ARCHITECT_DELIVERABLES
from app.bootstrap import create_opening_runtime
from app.core.config import PROJECT_DIR
from app.demos.dashboard_flow import BOARD_MEMBERS, DashboardFlow, connect_calendar, yes
from app.integrations.ai.local_schedule import LocalReplyWriter
from app.project_opening.board import result_for
from app.project_opening.mcp import create_server as opening_server

DEMO_THREAD = "dashboard-live:demo"
PROJECT_KIND = "dashboard_project"
ACTIVE_KEY = "dashboard:active-project"
# The consultant's account belongs to one holding; projects are for its subsidiaries.
GROUP_NAME = (
    os.getenv("DASHBOARD_GROUP_NAME", "Grupo Altavera").strip() or "Grupo Altavera"
)


_NOISE = re.compile(
    r"^\s*(?:[-*•]\s*)?(?:\[[^\]]*\]\s*)?(?:\(?\d{1,2}:\d{2}(?::\d{2})?\)?\s*[—–-]?\s*)?"
)


def parse_transcript(text):
    """Accept any pasted transcript: «Nombre: texto», Meet exports, headers or plain prose."""
    turns = []
    for raw in text.replace("**", "").replace("__", "").splitlines():
        had_marker = bool(_NOISE.match(raw).group(0).strip()) if raw.strip() else False
        line = _NOISE.sub("", raw).strip()
        if not line:
            continue
        name, sep, said = line.partition(":")
        if (
            sep
            and said.strip()
            and 1 <= len(name.strip()) <= 60
            and len(name.split()) <= 6
        ):
            turns.append([name.strip(), said.strip()])
        elif (
            had_marker and len(line.split()) <= 6 and not line.endswith((".", "?", "!"))
        ):
            turns.append([line, ""])  # "00:23 — Valeria Rojas" header; text follows.
        elif turns:
            turns[-1][1] = f"{turns[-1][1]} {line}".strip()
        else:
            turns.append(["Participante", line])
    return [(name, " ".join(said.split())) for name, said in turns if said.strip()]


class LiveDashboardFlow(DashboardFlow):
    def __init__(
        self,
        runtime,
        saver,
        portal,
        sessions,
        calendar_env,
        interpret_schedule,
        case_id=None,
        reset=False,
    ):
        self.runtime, self.store, self.portal = runtime, runtime.store, portal
        self.interpret_schedule = interpret_schedule
        client = getattr(interpret_schedule, "client", None)
        # The model phrases calendar answers; the calendar MCP still decides them.
        self.write_reply = (
            LocalReplyWriter(client, interpret_schedule.model) if client else None
        )
        self.said = ""
        self.demo_client = None
        self.activity = None
        self.calendar = connect_calendar(portal, sessions, calendar_env)
        # Agent 2 with real GitHub: repositories and issues go to its organization.
        opening = create_opening_runtime(
            os.getenv("WORKFLOW_DATABASE_URL", ""),
            PROJECT_DIR.parent / "insumos temporales de agente 1",
            PROJECT_DIR / "agents/2. meeting assistant/templates/architecture.md",
            approval_mode="direction",
        )
        sessions.callback(opening.close)
        self.opening = sessions.enter_context(
            portal.wrap_async_context_manager(
                Client(opening_server(opening.service, conversation=opening.conversation),
                       mode="legacy")
            )
        )
        # Agent 3: its MCP for state and decisions, and its Codex session for the work.
        database = os.getenv("WORKFLOW_DATABASE_URL", "")
        design, design_resources = architecture_service(database_url=database)
        sessions.callback(design_resources.close)
        self.architecture = sessions.enter_context(
            portal.wrap_async_context_manager(
                Client(architecture_server(design), mode="legacy")
            )
        )
        self.architect = CodexArchitect(
            self.store, PROJECT_DIR / "data" / "architecture-workspaces", database
        )
        # One stable thread: restarting the server resumes the same demo from PostgreSQL.
        # Each named project has its own chat thread; the active one survives restarts.
        self.config = {"configurable": {"thread_id": self._active_project()["thread"]}}
        if reset:
            saver.delete_thread(self.config["configurable"]["thread_id"])
        self.compile(
            saver,
            {
                "identify": self.identify,
                "confirm_client": self.confirm_client,
                "verify": self.verify,
                "slot": self.slot,
                "confirm_slot": self.confirm_slot,
                "project_name": self.project_name,
                "project_company": self.project_company,
                "meeting": self.meeting,
            },
        )
        self._ensure_sample()
        self.resume()
        if case_id:
            self.runtime.open_preparation(case_id)
            resumed = self.graph.get_state(self.config).values
            update = {"stage": "meeting", "case_id": case_id}
            self.graph.update_state(self.config, update, as_node="meeting")

    # Projects ---------------------------------------------------------------
    def _project(self, project_id):
        return self.store.get(f"{PROJECT_KIND}:{project_id}")

    def _active_project(self):
        active = self.store.get(ACTIVE_KEY) or {}
        project = self._project(active.get("id", ""))
        if project:
            return project
        projects = sorted(self.store.list(PROJECT_KIND), key=lambda p: p["created"])
        if not projects:
            # The demo that existed before projects keeps its thread.
            projects = [
                self._save_project(
                    {
                        "id": "demo",
                        "name": "",
                        "company": "",
                        "thread": DEMO_THREAD,
                        "created": self.store.clock(),
                    }
                )
            ]
        self.store.put(ACTIVE_KEY, "dashboard_active", {"id": projects[-1]["id"]})
        return projects[-1]

    def _save_project(self, project):
        self.store.put(f"{PROJECT_KIND}:{project['id']}", PROJECT_KIND, project)
        return project

    @staticmethod
    def _clean(value, field):
        value = " ".join(str(value or "").split())
        if len(value) > 80:
            raise ValueError(f"El {field} admite hasta 80 caracteres.")
        return value

    SAMPLE_ID = "sample-completed"

    def _ensure_sample(self):
        """A finished project to show what the end of the demo looks like."""
        if self._project(self.SAMPLE_ID):
            return
        thread = f"dashboard-live:{self.SAMPLE_ID}"
        self._save_project(
            {
                "id": self.SAMPLE_ID,
                "name": "Portal de seguimiento de envíos",
                "company": "Altavera Logística",
                "thread": thread,
                "created": self.store.clock() - 86400 * 30,
                "sample": True,
            }
        )
        done = "Proyecto completado: arquitectura, FinOps e ingeniería entregados al cliente."
        self.graph.update_state(
            {"configurable": {"thread_id": thread}},
            {
                "stage": "completed",
                "reply": done,
                "history": [
                    {
                        "author": "Agente 1: Engagement",
                        "text": "Cita agendada en Google Calendar.",
                    },
                    {
                        "author": "Agente 1: Engagement",
                        "text": "Recibí la transcripción de la reunión. Estoy preparando los documentos.",
                    },
                    {
                        "author": "Agente 1: Engagement",
                        "text": "Insumos aprobados por Stuart y enviados a Arquitectura.",
                    },
                    {"author": "Agente 1: Engagement", "text": done},
                ],
            },
            as_node="meeting",
        )

    def projects(self):
        active = self.config["configurable"]["thread_id"]
        rows = []
        for project in sorted(
            self.store.list(PROJECT_KIND), key=lambda p: p["created"]
        ):
            values = self.graph.get_state(
                {"configurable": {"thread_id": project["thread"]}}
            ).values
            rows.append(
                {
                    "id": project["id"],
                    "name": project["name"],
                    "company": project["company"],
                    "case_id": values.get("case_id"),
                    "stage": values.get("stage", "identify"),
                    "active": project["thread"] == active,
                    "sample": bool(project.get("sample")),
                }
            )
        return rows

    def _account_company(self):
        """Marco's company is account-wide: every project shares it."""
        projects = sorted(self.store.list(PROJECT_KIND), key=lambda p: p["created"])
        return next((p["company"] for p in reversed(projects) if p.get("company")), "")

    def create_project(self, name, company):
        project = self._save_project(
            {
                "id": uuid4().hex[:12],
                "name": self._clean(name, "nombre"),
                "company": self._clean(company, "nombre de la empresa")
                or self._account_company(),
                "thread": f"dashboard-live:{uuid4().hex}",
                "created": self.store.clock(),
            }
        )
        return self.select_project(project["id"])

    def rename_project(self, project_id, name, company):
        project = self._project(project_id)
        if not project:
            raise ValueError("Ese proyecto no existe.")
        company = self._clean(company, "nombre de la empresa")
        self._save_project({**project, "name": self._clean(name, "nombre")})
        if company:
            # Changing the company changes it for the whole account.
            for other in self.store.list(PROJECT_KIND):
                if other["company"] != company:
                    self._save_project({**other, "company": company})
        return self.snapshot()

    def select_project(self, project_id):
        project = self._project(project_id)
        if not project:
            raise ValueError("Ese proyecto no existe.")
        self.store.put(ACTIVE_KEY, "dashboard_active", {"id": project_id})
        self.config = {"configurable": {"thread_id": project["thread"]}}
        self.said = ""
        self.resume()
        return self.snapshot()

    # Errors the generation can stop on, told in plain words.
    PREPARATION_ERRORS = {
        "chatgpt_session_requires_attention": "La sesión de ChatGPT necesita volver a iniciarse.",
        "chatgpt_model_unavailable": "El modelo configurado no está disponible en la cuenta de ChatGPT.",
        "chatgpt_preparation_unavailable": "ChatGPT no respondió. Se puede reintentar.",
        "chatgpt_preparation_incomplete": "ChatGPT no terminó la respuesta. Se puede reintentar.",
        "chatgpt_preparation_budget_exhausted": "Se agotaron los intentos de generación de este expediente.",
        "model_output_or_citations_invalid": "La respuesta del modelo no pasó la validación.",
    }

    # ChatGPT account ------------------------------------------------------
    def _plan(self):
        import httpx

        from app.core.config import private_path
        from app.integrations.ai.plan_session import PlanSession

        if not getattr(self, "_plan_session", None):
            self._plan_client = httpx.Client(timeout=60, follow_redirects=False)
            self._plan_session = PlanSession(
                self._plan_client,
                private_path("chatgpt/meeting-assistant"),
                "http://127.0.0.1:8767/auth/callback",
            )
        return self._plan_session

    def chatgpt(self):
        import base64
        import json

        try:
            session = self._plan()
            session.load_session()
        except Exception:
            return {"connected": False, "email": None}
        email = None
        token = session.saved.get("id_token", "")
        if token.count(".") == 2:
            try:
                body = token.split(".")[1]
                claims = json.loads(
                    base64.urlsafe_b64decode(body + "=" * (-len(body) % 4))
                )
                email = claims.get("email")
            except ValueError:
                pass
        return {"connected": bool(session.access_token), "email": email}

    def chatgpt_login(self):
        """Open ChatGPT's sign-in; its callback lands on the same port the CLI uses."""
        import threading
        from http.server import BaseHTTPRequestHandler, HTTPServer
        from urllib.parse import parse_qs, urlparse

        session = self._plan()
        try:
            server = HTTPServer(("127.0.0.1", 8767), BaseHTTPRequestHandler)
        except OSError:
            raise ValueError(
                "Ya hay un inicio de sesión abierto. Termínalo o espera unos minutos."
            ) from None
        url = session.authorize()

        class Callback(BaseHTTPRequestHandler):
            def do_GET(self):
                query = urlparse(self.path)
                if query.path != "/auth/callback":
                    self.send_error(404)
                    return
                try:
                    session.finish({k: v[0] for k, v in parse_qs(query.query).items()})
                    page, code = "Cuenta de ChatGPT conectada. Ya puedes volver al dashboard.", 200
                except Exception:
                    page, code = "No se pudo conectar la cuenta. Vuelve a intentarlo.", 400
                server.done = True
                self.send_response(code)
                self.send_header("Content-Type", "text/html; charset=utf-8")
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(
                    f"<!doctype html><meta charset=utf-8><p style='font:16px system-ui;margin:3rem'>{page}</p>"
                    "<script>setTimeout(() => window.close(), 1500)</script>".encode()
                )

            def log_message(self, *_args):
                pass  # The callback URL carries a one-time code.

        server.RequestHandlerClass = Callback
        server.timeout, server.done = 1, False

        def serve():
            deadline = time.monotonic() + 600
            with server:
                while not server.done and time.monotonic() < deadline:
                    server.handle_request()

        threading.Thread(target=serve, daemon=True).start()
        return {"url": url}

    def chatgpt_logout(self):
        self._plan().sign_out()
        return self.snapshot()

    def generate_documents(self):
        """The user's click is the explicit authorization for this one generation."""
        case_id = self._case_id()
        if not case_id or not self.store.get(f"transcript:{case_id}"):
            raise ValueError("Primero hace falta la transcripción de la reunión.")
        if not self.chatgpt()["connected"]:
            raise ValueError("Conecta tu cuenta de ChatGPT para generar los documentos.")
        self.store.put(
            f"inference-grant:{case_id}",
            "inference_grant",
            {"case_id": case_id, "granted_at": self.store.clock(), "used": False},
        )
        for task in self.runtime.open_preparation(case_id).get("tasks") or []:
            if task["status"] == "failed":
                self.store.retry_job(task["id"])
        return self.snapshot()

    def _case_id(self):
        return self.graph.get_state(self.config).values.get("case_id")

    def _preparation(self, status, error):
        """Where document generation stands, for the map and the case panel."""
        waiting_ai = error == "real_inference_requires_explicit_activation" or (
            status in {"queued", "paused"}
            and not self.runtime.settings.inference_enabled
        )
        if waiting_ai and status != "processing":
            grant = self.store.get(f"inference-grant:{self._case_id()}") or {}
            if grant and not grant.get("used"):
                return {"state": "pending", "title": "Generación pendiente",
                        "detail": "Iniciando la generación…"}
            if self.chatgpt()["connected"]:
                return {"state": "pending", "title": "Generación pendiente",
                        "detail": "Lista para generar.", "action": "generate"}
            return {"state": "pending", "title": "Generación pendiente",
                    "detail": "Conecta tu cuenta de ChatGPT.", "action": "connect"}
        if status == "processing":
            return {
                "state": "generating",
                "title": "Generando documentos",
                "detail": "La IA está preparando el resumen, la ficha y la presentación.",
            }
        if waiting_ai:
            return {
                "state": "pending",
                "title": "Generación pendiente",
                "detail": "La transcripción está lista. La generación empezará cuando "
                "se active el procesamiento con IA.",
            }
        if status in {"queued", "paused"}:
            return {
                "state": "pending",
                "title": "Generación pendiente",
                "detail": "La transcripción está lista y la generación está por empezar.",
            }
        return {
            "state": "error",
            "title": "La generación se detuvo",
            "detail": self.PREPARATION_ERRORS.get(
                error,
                "La generación de documentos se detuvo. Revisa la configuración y reintenta.",
            ),
        }

    def resume(self):
        """The OTP approval lives in the calendar MCP process and dies with it."""
        state = self.graph.get_state(self.config).values
        if state.get("stage") in {
            "verify",
            "project_name",
            "project_company",
            "slot",
            "confirm_slot",
        } and state.get("client_code"):
            self.graph.update_state(
                self.config,
                {
                    "stage": "confirm_client",
                    "reply": "Retomamos donde quedamos. Por seguridad necesito verificar "
                    "su correo otra vez. ¿Le envío un código nuevo?",
                },
                as_node="confirm_client",
            )

    def remember(self, text, state):
        self.graph.update_state(
            self.config,
            {
                "history": [
                    {"author": "Tú", "text": text},
                    {"author": "Agente 2: Apertura"
                     if state.get("stage") in {"board", "direction"} or state.get("outcome")
                     else "Agente 1: Engagement", "text": state["reply"]},
                ]
            },
            as_node="identify",
        )
        return {**state, "history": self.graph.get_state(self.config).values["history"]}

    def simulate_meeting(self, text):
        """Store a typed transcript exactly as a browser capture of the Meet call would."""
        state = self.graph.get_state(self.config).values
        case_id = state.get("case_id")
        if not case_id or state.get("stage") != "meeting":
            raise ValueError(
                "Primero agenda la cita; la simulación usa ese expediente."
            )
        meeting = self.store.get(f"meeting:{case_id}") or {}
        turns = parse_transcript(text)
        if not turns:
            raise ValueError("Pega el texto de la transcripción.")
        began = datetime.fromisoformat(meeting.get("start") or state.get("slot"))
        segments, at = [], began + timedelta(seconds=4)
        for speaker, said in turns:
            segments.append(
                {
                    "speaker": speaker,
                    "at": at.astimezone(timezone.utc)
                    .isoformat(timespec="seconds")
                    .replace("+00:00", "Z"),
                    "text": said,
                }
            )
            # Captions advance with speech: ~150 words per minute plus a short pause.
            at += timedelta(seconds=max(3, len(said.split()) * 0.4 + 1.5))
        ended = at + timedelta(seconds=20)
        iso = lambda value: (
            value.astimezone(timezone.utc)
            .isoformat(timespec="seconds")
            .replace("+00:00", "Z")
        )
        capture_id = str(uuid4())
        meet_url = state.get("meet_url") or (
            f"https://meet.google.com/{meeting['meet_code']}"
            if meeting.get("meet_code")
            else ""
        )
        with self.store.lock(f"capture-case:{case_id}"):
            if self.store.get(f"transcript:{case_id}"):
                raise ValueError("Este expediente ya tiene una transcripción.")
            self.store.put(
                f"transcript:{case_id}",
                "transcript",
                {
                    "case_id": case_id,
                    "capture_id": capture_id,
                    "source": "transcriptonic_captions",
                    "meeting_url": meet_url,
                    "started_at": iso(began),
                    "ended_at": iso(ended),
                    "reporter_name": "Stuart",
                    "completion_evidence": "browser_capture_ended",
                    "segments": segments,
                    "text": "\n".join(
                        f"[{s['at']}] {s['speaker']}: {s['text']}" for s in segments
                    ),
                    "simulated": True,
                },
            )
            job_id = f"capture:{capture_id}"
            self.runtime.process.ensure(case_id, meeting.get("client_id"))
            self.runtime.process.internal(
                case_id, f"transcript.available:{job_id}", "transcript.available"
            )
            self.store.event(
                f"processed:{job_id}",
                case_id,
                "transcript.processed",
                {
                    "source": "transcriptonic_captions",
                    "capture_id": capture_id,
                    "capture_seconds": (ended - began).total_seconds(),
                },
            )
        # The chat only announces documents as they become ready.
        self.runtime.queue_transcript_preparation(case_id)
        return self.snapshot()

    def snapshot(self):
        state = self.graph.get_state(self.config).values
        stage = state.get("stage", "identify")
        case_id = state.get("case_id")
        meeting, status, revision, documents, package = {}, None, None, [], None
        preparation = None
        reply = state.get(
            "reply",
            "Hola, soy Alisa, la asistente de Stuart. Para agendar su reunión, "
            "¿me indica su código de cliente?",
        )
        if case_id:
            meeting = self.store.get(f"meeting:{case_id}") or {}
            current = self.runtime.open_preparation(case_id)
            status = current["status"]
            revision = current.get("revision")
            documents = current.get("documents", [])
            if status == "awaiting_review" and documents:
                stage = "review"
                reply = (
                    "Revisa los documentos y aprueba la revisión de este expediente."
                )
                package = self.runtime.service.get(case_id)["state"]["package"]
            elif status == "ready_for_stage_2":
                stage = "completed"
                reply = "Insumos aprobados. Continúa con el expediente en el Meeting Assistant."
            elif status in {"blocked", "queued", "processing", "paused"}:
                tasks = current.get("tasks") or []
                error = next(
                    (task.get("error") for task in tasks if task.get("error")), None
                )
                reply = current.get("message") or f"Preparación: {status}."
                if error:
                    reply += f" {error}"
                preparation = self._preparation(status, error)
                reply = preparation["detail"]
        process = (self.store.get(f"process:{case_id}") or {}) if case_id else {}
        opening = {}
        if status == "ready_for_stage_2":
            opening = self._direction_view(case_id)
            stage, reply = opening.pop("stage"), opening.pop("reply")
            process = {**process, "stage": opening.pop("process_stage")}
        return {
            "mode": "live",
            "schedule_model": self.interpret_schedule.model,
            "demo_client": self.demo_client,
            "process_stage": process.get("stage", 1),
            "process_status": process.get("status"),
            "stage": stage,
            "reply": reply,
            "case_id": case_id,
            "status": status,
            "revision": revision,
            "meet_url": state.get("meet_url")
            or (
                f"https://meet.google.com/{meeting['meet_code']}"
                if meeting.get("meet_code")
                else None
            ),
            "meeting_start": meeting.get("start") or state.get("slot"),
            "package": package,
            "documents": [
                {
                    "name": doc["name"],
                    "media_type": doc.get("media_type", ""),
                    "size": Path(doc["path"]).stat().st_size
                    if Path(doc["path"]).exists()
                    else None,
                }
                for doc in documents
            ],
            "handoffs": self.store.case_handoffs(case_id) if case_id else [],
            "mail": [],
            "architects": [],
            "board": None,
            "confirmation": None,
            "outcome": None,
            "history": state.get("history", []),
            "projects": self.projects(),
            **(
                {"process_stage": 7, "process_status": "completed"}
                if (self._current_project() or {}).get("sample")
                else {}
            ),
            "group": GROUP_NAME,
            "preparation": preparation
            or (
                {
                    "state": "ready",
                    "title": "Documentos listos",
                    "detail": "Revisa los documentos y aprueba la revisión.",
                }
                if documents and status != "ready_for_stage_2"
                else None
            ),
            "chatgpt": self.chatgpt(),
            "progress": (self.store.get(f"generation-progress:{case_id}") if case_id else None),
            "has_transcript": bool(case_id and self.store.get(f"transcript:{case_id}")),
            **opening,
            **(self._meeting_room(state) if opening else {}),
        }

    @staticmethod
    def _meeting_room(state):
        """Agent 2 runs the board meeting: Agent 1's files and chat stay behind."""
        history = state.get("history", [])
        last = max(
            (i for i, item in enumerate(history) if item["author"].startswith("Agente 1")),
            default=-1,
        )
        return {"documents": [], "package": None, "preparation": None,
                "has_transcript": False, "history": history[last + 1:]}

    def trace(self, title, status, detail=""):
        if self.activity:
            self.activity(title, status, detail)

    def call(self, client, tool, **arguments):
        title = f"MCP: {tool}"
        self.trace(title, "running", "Herramientas de agenda")
        try:
            result = super().call(client, tool, **arguments)
        except Exception:
            self.trace(title, "failed", "La herramienta no completó la operación.")
            raise
        if result.get("estado") == "calendario_requiere_autorizacion":
            self.trace(title, "failed", "Google Calendar requiere autorización.")
        else:
            self.trace(title, "done", "Respuesta recibida")
        return result

    def send(self, text, revision=None, *, activity=None):
        self.activity = activity
        try:
            return self.remember(text, self._send_live(text, revision))
        finally:
            self.activity = None

    def _send_live(self, text, revision):
        if (self._current_project() or {}).get("sample"):
            raise ValueError(
                "Este proyecto de ejemplo ya está completado. Abre una nueva conversación."
            )
        snapshot = self.snapshot()
        if snapshot["status"] == "ready_for_stage_2":
            return self._direction_answer(snapshot["case_id"], text)
        if snapshot["stage"] == "review":
            return self._approve(text, snapshot["case_id"], revision)
        if revision is not None:
            raise ValueError("La revisión cambió. Actualiza el estado del expediente.")
        return super().send(text)

    # ---- Agent 2 through its MCP ----
    # The dashboard is only an interface: it collects the board's votes (as paper or
    # Slack would) and relays answers. Queue, budget, architect, repository and issue
    # are decided and executed by Agent 2's guided opening.

    STEPS = {"queue_position": "priority", "budget": "budget",
             "architect": "architect", "confirm_creation": "confirm"}

    def _direction(self, case_id):
        return self.store.get(f"direction:{case_id}") or {"votes": {}}

    def _save_direction(self, case_id, d):
        self.store.put(f"direction:{case_id}", "direction", {**d, "case_id": case_id})

    def _board(self, d):
        return [{"id": key, "name": name, "choice": d["votes"].get(key)}
                for key, name in BOARD_MEMBERS.items()]

    def _direction_view(self, case_id):
        d = self._direction(case_id)
        view = {"board": self._board(d), "process_stage": 2, "architects": [],
                "confirmation": None, "outcome": None, "queue": [],
                "opening_error": None, "architecture_issue": None}
        if not d.get("session") and d.get("step") == "done":
            # The earlier dashboard copy faked this handoff: hand it to Agent 2 for real.
            d = self._reopen_with_agent(case_id, d)
        if not d.get("session"):
            return {**view, "stage": "board", "opening_step": "board",
                    "reply": f"La junta directiva debe votar: {len(d['votes'])} de "
                             f"{len(BOARD_MEMBERS)} votos. Se requieren todos a favor."}
        result = self.call(self.opening, "consultar_sesion_apertura", sesion_id=d["session"])
        return {**view, **self._agent_view(case_id, result)}

    def _reopen_with_agent(self, case_id, legacy):
        started = self.call(self.opening, "iniciar_apertura_guiada")
        d = {"votes": legacy["votes"], "session": started["session_id"]}
        self.call(self.opening, "responder_apertura_guiada", sesion_id=d["session"],
                  respuesta=case_id)
        self.call(self.opening, "responder_apertura_guiada", sesion_id=d["session"],
                  respuesta="sí")
        if legacy.get("priority"):
            self.call(self.opening, "responder_apertura_guiada", sesion_id=d["session"],
                      respuesta=str(legacy["priority"]))
        self._save_direction(case_id, d)
        return d

    def _agent_view(self, case_id, result):
        status = result["status"]
        if status == "waiting_for_answer":
            step = self.STEPS.get(result.get("field"), result.get("field"))
            extra = {}
            if step == "priority":
                extra["queue"] = [item.get("title") or item["case_id"][:8]
                                  for item in self.call(self.opening, "consultar_cola_proyectos")]
            if step == "architect":
                extra["architects"] = [{"login": a["github_login"], "name": a["name"]}
                                       for a in self.store.architects()]
            return {**extra, "stage": "direction", "opening_step": step,
                    "opening_error": result.get("error"),
                    "confirmation": result.get("summary"),
                    "reply": "\n".join(filter(None, [result.get("error"), result["question"]]))}
        if status == "step_pending":
            return {"stage": "direction", "opening_step": "pending",
                    "reply": result["next_action"]}
        if status == "rejected":
            return {"stage": "completed", "outcome": "rejected", "opening_step": "rejected",
                    "reply": "Dirección no aprobó el proyecto. El agente 2 registró el "
                             "rechazo y el Engagement Manager se encarga."}
        if status == "cancelled":
            return {"stage": "completed", "outcome": "cancelled", "opening_step": "cancelled",
                    "reply": "Se canceló la apertura."}
        record = self.call(self.opening, "consultar_apertura", expediente_id=case_id)
        issue = record.get("issue") or {}
        if record.get("status") != "delivered":
            return {"stage": "direction", "opening_step": "pending",
                    "reply": f"El agente 2 está abriendo el proyecto ({record.get('status')})."}
        return {"stage": "completed", "outcome": "delivered", "process_stage": 3,
                "opening_step": "done", "architecture_issue": issue, "board": None,
                **self._architecture_view(case_id, issue, record)}

    def _architecture_view(self, case_id, issue, record):
        """After the handoff Agent 3 works on its own; the architect only decides."""
        run = self.architect.status(case_id)
        if not run and issue:
            handoff = self.call(self.opening, "obtener_handoff_arquitectura",
                                expediente_id=case_id)
            run = self.architect.start(case_id, record["repository"]["full_name"],
                                       issue["url"], handoff)
        try:
            design = self.call(self.architecture, "consultar_arquitectura",
                               expediente_id=case_id)["state"]
        except Exception:
            design = {}
        documents = set(design.get("documents") or {})
        running = (run or {}).get("status") == "running"

        def produced(files):
            return any(name in documents or (name.endswith("*.json") and any(
                doc.startswith(name.split("*")[0]) for doc in documents)) for name in files)

        status = design.get("status")
        if not issue:
            detail = "No hay issue de Arquitectura real; reabre el proyecto con el agente 2."
        elif running:
            detail = f"Codex ({run['model']}, {run['effort']}) está generando el diseño."
        elif (run or {}).get("status") == "failed":
            detail = f"La generación falló: {run.get('error')}"
        elif status == "awaiting_review":
            detail = "Diseño listo para la decisión del arquitecto."
        else:
            detail = f"Estado del diseño: {status or 'sin iniciar'}."
        return {
            "architecture": {
                "issue": issue,
                "status": detail,
                "deliverables": [
                    {**item, "status": "done" if produced(item["files"])
                     else "running" if running else "pending"}
                    for item in ARCHITECT_DELIVERABLES
                ],
                "decision": {"revision": design["revision"],
                             "artifact_sha256": design["artifact_sha256"],
                             "architect": (record or {}).get("architect")}
                if status == "awaiting_review" else None,
                "decided": design.get("decision"),
            },
            "reply": "",
        }

    def architecture_decision(self, approve):
        snapshot = self.snapshot()
        decision = (snapshot.get("architecture") or {}).get("decision")
        if not decision:
            raise ValueError("El diseño todavía no está listo para decidir.")
        self.call(self.architecture, "revisar_arquitectura",
                  expediente_id=snapshot["case_id"], revision=decision["revision"],
                  artifact_sha256=decision["artifact_sha256"],
                  decision="approve" if approve else "revise",
                  comentarios="" if approve else "El arquitecto no aprobó la propuesta.")
        return self.snapshot()

    def vote(self, member, approve):
        snapshot = self.snapshot()
        case_id = snapshot["case_id"]
        if snapshot["status"] != "ready_for_stage_2":
            raise ValueError("El expediente todavía no llega a la junta.")
        if member not in BOARD_MEMBERS:
            raise ValueError("El integrante no pertenece a la junta.")
        d = self._direction(case_id)
        if d.get("session"):
            raise ValueError("La votación ya cerró.")
        if member in d["votes"]:
            raise ValueError("El voto de ese integrante ya quedó registrado.")
        d["votes"][member] = "approve" if approve else "reject"
        self.trace("Voto de la junta", "done", BOARD_MEMBERS[member])
        status = result_for({"members": BOARD_MEMBERS, "votes": {
            k: {"choice": v} for k, v in d["votes"].items()}})
        if status != "open":
            # The board's outcome is the only thing Agent 2 receives from this interface.
            started = self.call(self.opening, "iniciar_apertura_guiada")
            d["session"] = started["session_id"]
            self.call(self.opening, "responder_apertura_guiada",
                      sesion_id=d["session"], respuesta=case_id)
            self.call(self.opening, "responder_apertura_guiada", sesion_id=d["session"],
                      respuesta="sí" if status == "approved" else "no")
        self._save_direction(case_id, d)
        return self.snapshot()

    def _direction_answer(self, case_id, text):
        d = self._direction(case_id)
        if not d.get("session"):
            raise ValueError("La junta todavía no termina de votar.")
        current = self.call(self.opening, "consultar_sesion_apertura", sesion_id=d["session"])
        if current["status"] == "step_pending":
            self.call(self.opening, "reanudar_apertura_guiada", sesion_id=d["session"])
        elif current["status"] == "waiting_for_answer":
            self.call(self.opening, "responder_apertura_guiada",
                      sesion_id=d["session"], respuesta=text.strip())
        else:
            raise ValueError("Esta etapa no recibe mensajes.")
        self.trace("Agente 2", "done", "respuesta enviada por MCP")
        return self.snapshot()

    def confirm_client(self, state, runtime):
        if not yes(runtime.context["text"]):
            return super().confirm_client(state, runtime)
        result = self.call(
            self.calendar,
            "iniciar_verificacion_cliente",
            codigo_cliente=state["client_code"],
        )
        if result["estado"] != "code_sent":
            return {
                "stage": "confirm_client",
                "reply": result.get("respuesta_para_decir")
                or "El correo no pudo enviarse. Verifica el registro y la configuración de Gmail.",
            }
        return {
            "stage": "verify",
            "reply": "Envié el código al correo registrado. Escríbelo aquí.",
        }

    def verify(self, state, runtime):
        result = super().verify(state, runtime)
        if result["reply"] == "Código reenviado a la bandeja.":
            result["reply"] = "Reenvié el código al correo registrado."
        elif "Revisa la bandeja" in result["reply"]:
            result["reply"] = (
                "El código no se verificó. Revisa tu correo o escribe «reenviar»."
            )
        if result.get("stage") == "slot":
            # Name the project before choosing a time, so every case is identifiable.
            result["stage"] = "project_name"
            result["reply"] = (
                "Listo, su correo quedó verificado. "
                "¿Cómo se llama el proyecto que quiere conversar con Stuart?"
            )
        return result

    def _current_project(self):
        thread = self.config["configurable"]["thread_id"]
        return next(
            (p for p in self.store.list(PROJECT_KIND) if p["thread"] == thread), None
        )

    def project_name(self, state, runtime):
        name = self._clean(runtime.context["text"].strip(" .«»\"'"), "nombre")
        if len(name) < 2:
            return {"reply": "¿Me repite el nombre del proyecto?"}
        project = self._current_project()
        if project:
            self._save_project({**project, "name": name})
        if project and project.get("company"):
            # The account already has its company; go straight to the schedule.
            return {
                "stage": "slot",
                "reply": f"Perfecto, «{name}». ¿Qué día y a qué hora le gustaría reunirse "
                "con Stuart? Tengo espacios de ocho a doce y de una a cinco.",
            }
        return {
            "stage": "project_company",
            "reply": f"Perfecto, «{name}». ¿Para cuál empresa de {GROUP_NAME} es el proyecto?",
        }

    def project_company(self, state, runtime):
        company = self._clean(
            runtime.context["text"].strip(" .«»\"'"), "nombre de la empresa"
        )
        if len(company) < 2:
            return {"reply": f"¿Me repite el nombre de la empresa de {GROUP_NAME}?"}
        for other in self.store.list(PROJECT_KIND):
            self._save_project({**other, "company": company})
        return {
            "stage": "slot",
            "reply": f"Anotado: {company}. ¿Qué día y a qué hora le gustaría reunirse con "
            "Stuart? Tengo espacios de ocho a doce y de una a cinco.",
        }

    def humanize(self, facts):
        if not self.write_reply or not facts:
            return facts
        return self.write_reply(self.said, facts, fallback=facts)

    def consult_slot(self, day, time):
        result = super().consult_slot(day, time)
        if not result.get("slot"):
            result["reply"] = self.humanize(result["reply"])
        return result

    def _offer(self, text, known_day=None):
        self.said = text
        title = f"Ollama ({self.interpret_schedule.model})"
        self.trace(title, "running", "Interpretando el día y la hora propuestos")
        try:
            # Read the new message on its own first: passing the previous day made the
            # model keep it and take "mañana" as the hour.
            proposal = self.interpret_schedule(text)
            if not proposal.day and known_day:
                proposal = self.interpret_schedule(text, known_day)
                proposal.day = proposal.day or known_day
        except ValueError:
            self.trace(title, "failed", "No se obtuvo una propuesta de horario válida.")
            raise
        self.trace(
            title,
            "done",
            f"Día «{proposal.day}», hora «{proposal.time}»"
            if proposal.day and proposal.time
            else "La propuesta requiere más información.",
        )
        if not proposal.day or not proposal.time:
            return {
                "stage": "slot",
                "slot": "",
                "proposed_day": proposal.day,
                "pending_time": None,
                "reply": f"Perfecto, {proposal.day}. ¿A qué hora le queda bien? "
                "Tengo espacios de ocho a doce y de una a cinco."
                if proposal.day
                else "¿Qué día y a qué hora le gustaría? Por ejemplo, mañana a las diez.",
            }
        return {
            **self.consult_slot(proposal.day, proposal.time),
            "proposed_day": proposal.day,
        }

    def slot(self, state, runtime):
        text = runtime.context["text"]
        pending, day = state.get("pending_time"), state.get("proposed_day")
        self.said = text
        if pending and day and not any(char.isdigit() for char in text):
            # Answer to the MCP question (morning or evening): add it to the hour.
            return {**self.consult_slot(day, f"{pending} {text}"), "proposed_day": day}
        return super().slot(state, runtime)

    def confirm_slot(self, state, runtime):
        text = runtime.context["text"]
        if not yes(text):
            if text.casefold().strip(" .") == "no":
                return {
                    "stage": "slot",
                    "reply": "Claro, sin problema. ¿Qué otro día u hora le queda mejor?",
                }
            return self._offer(text, state.get("proposed_day"))
        booked = self.call(
            self.calendar,
            "agendar_reunion",
            inicio=state["slot"],
            nombre="Cliente",
            tema="Descubrimiento de necesidades",
        )
        if booked.get("estado") != "agendada":
            return {
                "stage": "slot",
                "reply": self.humanize(
                    booked.get(
                        "error",
                        "Uy, ese espacio no me quedó libre. ¿Le busco otra hora?",
                    )
                ),
            }
        case_id = next(
            (
                meeting["case_id"]
                for meeting in self.store.list("meeting")
                if meeting["calendar_event_id"] == booked["evento_id"]
            ),
            None,
        )
        if not case_id:
            raise ValueError(
                "Google Calendar confirmó la cita. Falta registrar el expediente en el workflow."
            )
        return {
            "stage": "meeting",
            "case_id": case_id,
            "meet_url": booked.get("enlace_meet"),
            "reply": "Cita agendada en Google Calendar.",
        }

    def meeting(self, state, runtime):
        return {}

    def _approve(self, text, case_id, revision):
        if not yes(text):
            raise ValueError("Para confirmar, pulsa Aprobar insumos.")
        current = self.runtime.open_preparation(case_id)
        if (
            current["status"] != "awaiting_review"
            or current["revision"] != revision
            or not current["documents"]
        ):
            raise ValueError("La revisión cambió. Actualiza el estado del expediente.")
        self.runtime.service.begin_review(case_id, revision)
        self.runtime.service.review(case_id, revision, "approve")
        return self.snapshot()

    def documents(self):
        case_id = self._case_id()
        if not case_id:
            return []
        return self.runtime.open_preparation(case_id).get("documents", [])

    def archive_name(self):
        import re as _re

        project = self._current_project() or {}
        slug = _re.sub(r"[^a-z0-9]+", "-", (project.get("name") or "insumos").lower()).strip("-")
        return f"{slug or 'insumos'}-insumos.zip"

    def document_bytes(self, name):
        """Generated files are also kept in PostgreSQL; serve them if the disk copy is gone."""
        import base64

        case_id = self._case_id()
        if not case_id:
            return None
        revision = self.runtime.open_preparation(case_id).get("revision")
        saved = self.store.get(f"generated-files:{case_id}:{revision}") or {}
        data = saved.get("contents", {}).get(name)
        return base64.b64decode(data) if data else None

    def document(self, name):
        case_id = self.graph.get_state(self.config).values.get("case_id")
        if case_id:
            current = self.runtime.open_preparation(case_id)
            return next(
                (doc for doc in current.get("documents", []) if doc["name"] == name),
                None,
            )
        return None
