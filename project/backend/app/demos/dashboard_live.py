"""Local operator dashboard over the real scheduling and document workflow."""

import os
import re
import time
from datetime import datetime, timedelta, timezone
from fnmatch import fnmatchcase
from pathlib import Path
from uuid import uuid4

from mcp.client import Client

from app.architecture.codex_runner import CodexArchitect
from app.architecture.diagram_layout import arrange_saved_awsdac, clean_diagram_text
from app.architecture.mcp_server import create_server as architecture_server
from app.architecture.mcp_server import create_service as architecture_service
from app.architecture.models import ARCHITECT_DELIVERABLES
from app.bootstrap import create_opening_runtime
from app.core.config import PROJECT_DIR
from app.delivery.closure import REPORT_DELIVERABLES, ProjectClosure
from app.delivery.engineering_models import ENGINEERING_DELIVERABLES
from app.delivery.engineering_runner import CodexEngineer
from app.demos.dashboard_flow import BOARD_MEMBERS, DashboardFlow, connect_calendar, yes
from app.finops.codex_runner import CodexFinOps
from app.finops.mcp_server import create_server as finops_server
from app.finops.mcp_server import create_service as finops_service
from app.finops.models import FINOPS_DELIVERABLES
from app.integrations.ai.local_schedule import LocalReplyWriter
from app.project_opening.board import result_for
from app.project_opening.mcp import create_server as opening_server

DEMO_THREAD = "dashboard-live:demo"
# What the architect's "no" asks for: a design built only from catalog baselines.
ARCHITECT_CORRECTION = (
    "El arquitecto no aprobó la propuesta. Rehaz el diseño usando exclusivamente "
    "módulos y perfiles baseline del catálogo: cada recurso debe tener su baseline "
    "real y missing_baselines debe quedar vacío. Lo que no tenga baseline va a "
    "open_questions, sin incluirlo en recursos, topología ni costos."
)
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
                Client(
                    opening_server(opening.service, conversation=opening.conversation),
                    mode="legacy",
                )
            )
        )
        # Agent 3: its MCP for state and decisions, and its Codex session for the work.
        database = os.getenv("WORKFLOW_DATABASE_URL", "")
        design, design_resources = architecture_service(database_url=database)
        self.architecture_design = design
        sessions.callback(design_resources.close)
        self.architecture = sessions.enter_context(
            portal.wrap_async_context_manager(
                Client(architecture_server(design), mode="legacy")
            )
        )
        self.architect = CodexArchitect(
            self.store,
            PROJECT_DIR / "data" / "architecture-workspaces",
            database,
            design,
        )
        # Agent 4: same pattern; it starts once Architecture approves a revision.
        cost, cost_resources = finops_service(database_url=database)
        self.finops_costs = cost
        sessions.callback(cost_resources.close)
        self.finops = sessions.enter_context(
            portal.wrap_async_context_manager(
                Client(finops_server(cost), mode="legacy")
            )
        )
        self.finops_agent = CodexFinOps(
            self.store,
            PROJECT_DIR / "data" / "finops-workspaces",
            database,
            cost,
            data_dir=cost.output_dir.parent,
        )
        # Agents 5 and 6 need PostgreSQL and their operators; without them the
        # dashboard still runs and says what is missing.
        self.engineering = self.engineer = self.engineering_publication = None
        self.engineering_error = self.closure_error = None
        try:
            from app.bootstrap import create_engineering_runtime

            engineering = create_engineering_runtime(
                database,
                PROJECT_DIR
                / os.getenv(
                    "ENGINEERING_ARTIFACTS_DIR", "generated/engineering-inputs"
                ),
                os.getenv("ENGINEERING_OPERATOR", ""),
                checkpoint_url=os.getenv("WORKFLOW_CHECKPOINT_URL") or None,
            )
            sessions.callback(engineering.close)
            self.engineering = engineering.service
            self.engineering_publication = engineering.publication
            self.engineer = CodexEngineer(
                self.store,
                PROJECT_DIR / "data" / "engineering-workspaces",
                database,
                engineering.service,
            )
        except Exception as error:
            self.engineering_error = f"Ingeniería no está configurada: {error}"
        from app.delivery.fast_engineering import FastEngineering

        self.fast_engineering = FastEngineering(
            self.store, PROJECT_DIR / "data" / "engineering-workspaces"
        )
        self.closure = None
        try:
            from app.bootstrap import create_report_runtime
            from app.delivery.review import configured_manager

            report = create_report_runtime(
                os.environ["DELIVERY_DATABASE_URL"],
                database,
                configured_manager(),
                checkpoint_url=os.getenv("WORKFLOW_CHECKPOINT_URL") or None,
            )
            sessions.callback(report.close)
            self.closure = ProjectClosure(
                report.repository, report.service, report.operator
            )
        except Exception as error:
            self.closure_error = f"El informe ejecutivo no está configurado: {error}"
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
        self._sync_registry(rows)
        return rows

    def _sync_registry(self, rows):
        """The case registry starts with calendar placeholders; give it the names
        Marco configured so every agent reads the real company and project."""
        registry = {p["case_id"]: p for p in self.store.project_list(None)}
        for row in rows:
            entry = registry.get(row["case_id"])
            if (
                entry
                and row["name"]
                and row["company"]
                and (entry["title"], entry["company"]) != (row["name"], row["company"])
            ):
                self.store.register_project(
                    entry["case_id"],
                    entry["project_id"],
                    row["name"],
                    row["company"],
                    entry["manager_id"],
                    opened_at=entry["opened_at"],
                    is_fictitious=bool(entry["is_fictitious"]),
                )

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
                    page, code = (
                        "Cuenta de ChatGPT conectada. Ya puedes volver al dashboard.",
                        200,
                    )
                except Exception:
                    page, code = (
                        "No se pudo conectar la cuenta. Vuelve a intentarlo.",
                        400,
                    )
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
            raise ValueError(
                "Conecta tu cuenta de ChatGPT para generar los documentos."
            )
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
                return {
                    "state": "pending",
                    "title": "Generación pendiente",
                    "detail": "Iniciando la generación…",
                }
            if self.chatgpt()["connected"]:
                return {
                    "state": "pending",
                    "title": "Generación pendiente",
                    "detail": "Lista para generar.",
                    "action": "generate",
                }
            return {
                "state": "pending",
                "title": "Generación pendiente",
                "detail": "Conecta tu cuenta de ChatGPT.",
                "action": "connect",
            }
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
                    {
                        "author": "Agente 2: Apertura"
                        if state.get("stage") in {"board", "direction"}
                        or state.get("outcome")
                        else "Agente 1: Engagement",
                        "text": state["reply"],
                    },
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

        def iso(value: datetime) -> str:
            return (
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
        # Sync names first: Agent 2 reads the registry when it opens a session.
        projects = self.projects()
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
        snapshot = {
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
            "projects": projects,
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
            "progress": (
                self.store.get(f"generation-progress:{case_id}") if case_id else None
            ),
            "has_transcript": bool(case_id and self.store.get(f"transcript:{case_id}")),
            **opening,
        }
        if opening:
            snapshot.update(self._meeting_room(state, snapshot["documents"]))
            snapshot["archive"]["2"].update(snapshot.pop("opening_archive", None) or {})
        return snapshot

    @staticmethod
    def _meeting_room(state, documents=()):
        """Agent 2 runs the board meeting: Agent 1's files and chat stay behind.

        They are kept read-only in "archive" so the map can show past stages.
        """
        history = state.get("history", [])
        last = max(
            (
                i
                for i, item in enumerate(history)
                if item["author"].startswith("Agente 1")
            ),
            default=-1,
        )
        archive = {
            "1": {"history": history[: last + 1], "documents": list(documents)},
            "2": {"history": history[last + 1 :], "documents": []},
        }
        return {
            "documents": [],
            "package": None,
            "preparation": None,
            "has_transcript": False,
            "history": history[last + 1 :],
            "archive": archive,
        }

    def trace(self, title, status, detail=""):
        if self.activity:
            self.activity(title, status, detail)

    READ_ONLY_TOOLS = ("consultar_", "obtener_", "observar_")

    def _work_phase(self, client, tool):
        """Stage whose process time an agent operation counts toward, if any."""
        if tool.startswith(self.READ_ONLY_TOOLS):
            return None
        phases = {
            id(getattr(self, "opening", None)): ("stage-2", "opening-agent"),
            id(getattr(self, "architecture", None)): ("stage-3", "architecture-agent"),
            id(getattr(self, "finops", None)): ("stage-4", "finops-agent"),
        }
        return phases.get(id(client))

    def call(self, client, tool, **arguments):
        title = f"MCP: {tool}"
        self.trace(title, "running", "Herramientas de agenda")
        # Process time: only the time an agent operation actually runs.
        phase = self._work_phase(client, tool)
        case_id = arguments.get("expediente_id") or (phase and self._case_id())
        session = None
        if phase and case_id:
            try:
                session = self.store.start_work(case_id, phase[0], phase[1], "agent")
            except Exception:
                session = None
        try:
            result = super().call(client, tool, **arguments)
        except Exception:
            self.trace(title, "failed", "La herramienta no completó la operación.")
            raise
        finally:
            if session:
                try:
                    self.store.stop_work(session, phase[1])
                except Exception:
                    pass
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

    STEPS = {
        "queue_position": "priority",
        "budget": "budget",
        "architect": "architect",
        "confirm_creation": "confirm",
    }

    def _direction(self, case_id):
        return self.store.get(f"direction:{case_id}") or {"votes": {}}

    def _save_direction(self, case_id, d):
        self.store.put(f"direction:{case_id}", "direction", {**d, "case_id": case_id})

    def _board(self, d):
        return [
            {"id": key, "name": name, "choice": d["votes"].get(key)}
            for key, name in BOARD_MEMBERS.items()
        ]

    def _direction_view(self, case_id):
        d = self._direction(case_id)
        view = {
            "board": self._board(d),
            "process_stage": 2,
            "architects": [],
            "confirmation": None,
            "outcome": None,
            "queue": [],
            "opening_error": None,
            "architecture_issue": None,
        }
        if not d.get("session") and d.get("step") == "done":
            # The earlier dashboard copy faked this handoff: hand it to Agent 2 for real.
            d = self._reopen_with_agent(case_id, d)
        if not d.get("session"):
            return {
                **view,
                "stage": "board",
                "opening_step": "board",
                "reply": f"La junta directiva debe votar: {len(d['votes'])} de "
                f"{len(BOARD_MEMBERS)} votos. Se requieren todos a favor.",
            }
        result = self.call(
            self.opening, "consultar_sesion_apertura", sesion_id=d["session"]
        )
        agent = self._agent_view(case_id, result)
        if agent.get("outcome") == "delivered":
            # Keep the votes and the opening card so the map can replay stage 2.
            agent["opening_archive"] = {
                "board": self._board(d),
                "confirmation": self._with_architect_name(result.get("summary")),
            }
        return {**view, **agent}

    def _reopen_with_agent(self, case_id, legacy):
        started = self.call(self.opening, "iniciar_apertura_guiada")
        d = {"votes": legacy["votes"], "session": started["session_id"]}
        self.call(
            self.opening,
            "responder_apertura_guiada",
            sesion_id=d["session"],
            respuesta=case_id,
        )
        self.call(
            self.opening,
            "responder_apertura_guiada",
            sesion_id=d["session"],
            respuesta="sí",
        )
        if legacy.get("priority"):
            self.call(
                self.opening,
                "responder_apertura_guiada",
                sesion_id=d["session"],
                respuesta=str(legacy["priority"]),
            )
        self._save_direction(case_id, d)
        return d

    def _with_architect_name(self, summary):
        """The summary carries the GitHub login; the card shows the person."""
        if not summary or not summary.get("architect"):
            return summary
        name = next(
            (
                a["name"]
                for a in self.store.architects()
                if a["github_login"] == summary["architect"]
            ),
            None,
        )
        return {**summary, "architect_name": name}

    def _agent_view(self, case_id, result):
        status = result["status"]
        if status == "waiting_for_answer":
            step = self.STEPS.get(result.get("field"), result.get("field"))
            extra = {}
            if step == "priority":
                extra["queue"] = [
                    item.get("title") or item["case_id"][:8]
                    for item in self.call(self.opening, "consultar_cola_proyectos")
                ]
            if step == "architect":
                extra["architects"] = [
                    {"login": a["github_login"], "name": a["name"]}
                    for a in self.store.architects()
                ]
            return {
                **extra,
                "stage": "direction",
                "opening_step": step,
                "opening_error": result.get("error"),
                "confirmation": self._with_architect_name(result.get("summary")),
                "reply": "\n".join(
                    filter(None, [result.get("error"), result["question"]])
                ),
            }
        if status == "step_pending":
            return {
                "stage": "direction",
                "opening_step": "pending",
                "reply": result["next_action"],
            }
        if status == "rejected":
            return {
                "stage": "completed",
                "outcome": "rejected",
                "opening_step": "rejected",
                "reply": "Dirección no aprobó el proyecto. El agente 2 registró el "
                "rechazo y el Engagement Manager se encarga.",
            }
        if status == "cancelled":
            return {
                "stage": "completed",
                "outcome": "cancelled",
                "opening_step": "cancelled",
                "reply": "Se canceló la apertura.",
            }
        record = self.call(self.opening, "consultar_apertura", expediente_id=case_id)
        issue = record.get("issue") or {}
        if record.get("status") != "delivered":
            return {
                "stage": "direction",
                "opening_step": "pending",
                "reply": f"El agente 2 está abriendo el proyecto ({record.get('status')}).",
            }
        return {
            "stage": "completed",
            "outcome": "delivered",
            "process_stage": 3,
            "opening_step": "done",
            "architecture_issue": issue,
            "board": None,
            **self._architecture_view(case_id, issue, record),
            **self._later_stages(case_id, record),
        }

    def _architecture_view(self, case_id, issue, record):
        """After the handoff Agent 3 works on its own; the architect only decides."""
        run = self.architect.status(case_id)
        if not run and issue:
            run = self._start_architecture(case_id, issue, record)
        try:
            design = self.call(
                self.architecture, "consultar_arquitectura", expediente_id=case_id
            )["state"]
        except Exception:
            design = {}
        if design.get("status") == "blocked_for_finops_inputs":
            # Approved but missing usage: Agent 3 fills it in place, no new design.
            design = self.call(
                self.architecture,
                "completar_consumo_arquitectura",
                expediente_id=case_id,
            )["state"]
        running = (run or {}).get("status") == "running"
        failed = (run or {}).get("status") == "failed"
        # Una revisión rechazada o en regeneración no se muestra: cada entregable
        # aparece como generando o pendiente hasta que llegue la revisión nueva.
        superseded = running or design.get("status") == "changes_requested"
        documents = {} if superseded else design.get("documents") or {}
        document_names = sorted(documents)
        if (
            "architecture.aws-dac.yaml" in documents
            and "architecture.png" not in documents
        ):
            document_names.append("architecture.png")
        deliverables = []
        for item in ARCHITECT_DELIVERABLES:
            available = [
                name
                for pattern in item["files"]
                for name in document_names
                if fnmatchcase(name, pattern)
            ]
            deliverables.append(
                {
                    **item,
                    "available_files": available,
                    "status": "done"
                    if available
                    else "running"
                    if running
                    else "pending",
                }
            )

        status = design.get("status")
        if not issue:
            detail = (
                "No hay issue de Arquitectura real; reabre el proyecto con el agente 2."
            )
        elif running:
            detail = (
                f"Codex ({run['model']}, {run['effort']}) está generando el diseño."
            )
        elif status == "awaiting_review":
            detail = "Diseño listo para la decisión del arquitecto."
        elif status == "ready_for_finops":
            handoff = getattr(self, "finops_handoff", None) or {}
            if handoff.get("status") == "delivered":
                detail = (
                    "Entregado a FinOps: PR "
                    f"{handoff['pull_request']['url']} integrado en main, issue de "
                    f"arquitectura cerrado e issue {handoff['finops_issue']['url']} creado."
                )
            elif handoff.get("error"):
                detail = f"No se pudo entregar a FinOps en GitHub: {handoff['error']}"
            else:
                detail = "Integrando el diseño en main y creando el issue de FinOps…"
        elif status == "blocked_for_finops_inputs":
            missing = len((design.get("handoff") or {}).get("blocking_reasons") or [])
            detail = (
                "Diseño aprobado, pero FinOps no puede costearlo: faltan "
                f"{missing} cantidades o procedencias de consumo."
            )
        elif failed:
            detail = self.architect.failure_message(run)
        else:
            detail = f"Estado del diseño: {status or 'sin iniciar'}."
        return {
            "architecture": {
                "issue": issue,
                "status": detail,
                "running": running,
                "started_at": (run or {}).get("started_at") if running else None,
                "failed": (failed and status != "awaiting_review")
                or status == "blocked_for_finops_inputs",
                "blocked_for_finops": status == "blocked_for_finops_inputs",
                "handoff_pending": status == "ready_for_finops"
                and bool((getattr(self, "finops_handoff", None) or {}).get("pending")),
                "can_retry": bool(
                    issue
                    and not running
                    and (failed and status in (None, "changes_requested"))
                ),
                "case_id": case_id,
                "revision": design.get("revision"),
                "document_names": document_names,
                "deliverables": deliverables,
                "decision": {
                    "revision": design["revision"],
                    "artifact_sha256": design["artifact_sha256"],
                    "architect": (record or {}).get("architect"),
                }
                if status == "awaiting_review"
                else None,
                "decided": design.get("decision"),
            },
            "reply": "",
        }

    def _finops_handoff(self, case_id, record):
        """Agent 3 hands off on GitHub (PR into main, issues) before FinOps starts."""
        try:
            done = self.call(
                self.architecture, "consultar_entrega_finops", expediente_id=case_id
            )
            if done.get("status") != "delivered":
                done = self.call(
                    self.architecture,
                    "entregar_a_finops",
                    expediente_id=case_id,
                    repositorio=record["repository"]["full_name"],
                    issue=record["issue"]["number"],
                    asignado=os.getenv("FINOPS_GITHUB_LOGIN")
                    or record.get("architect")
                    or (record.get("issue") or {}).get("assignee")
                    or "",
                )
            # FinOps (Codex) starts only when it can really receive the handoff:
            # receiving it and validating the issue are deterministic, done here.
            revision = self.call(
                self.architecture, "consultar_arquitectura", expediente_id=case_id
            )["state"]["revision"]
            handoff = self.call(
                self.architecture,
                "obtener_handoff_finops",
                expediente_id=case_id,
                revision=revision,
            )
            done_intakes = self.__dict__.setdefault("finops_intakes", set())
            if self._finops_with_codex() and (case_id, revision) not in done_intakes:
                try:
                    self.call(
                        self.finops,
                        "recibir_handoff_arquitectura",
                        expediente_id=case_id,
                        handoff=handoff,
                    )
                except Exception as error:
                    if "ya" not in str(error).lower():
                        raise
                snapshot = self.call(
                    self.architecture, "observar_issue_finops", expediente_id=case_id
                )
                self.call(
                    self.finops,
                    "validar_issue_finops",
                    expediente_id=case_id,
                    revision=revision,
                    issue=snapshot,
                )
                done_intakes.add((case_id, revision))
            self.finops_handoff = done
            return done.get("status") == "delivered"
        except Exception as error:
            self.finops_handoff = {"error": str(error), "pending": True}
            return False

    def architecture_handoff(self, case_id):
        """Button: run the deterministic GitHub handoff to FinOps again."""
        if case_id != self._case_id():
            raise ValueError("El expediente activo cambió. Actualiza el dashboard.")
        record = self.call(self.opening, "consultar_apertura", expediente_id=case_id)
        self.call(
            self.architecture,
            "entregar_a_finops",
            expediente_id=case_id,
            repositorio=record["repository"]["full_name"],
            issue=record["issue"]["number"],
            asignado=os.getenv("FINOPS_GITHUB_LOGIN")
            or (record.get("issue") or {}).get("assignee")
            or "",
        )
        return self.snapshot()

    def _engineering_handoff(self, case_id, record, revision):
        """Agent 4 hands off on GitHub (costs PR, issues) before engineering starts."""
        try:
            done = self.call(
                self.finops,
                "consultar_entrega_ingenieria",
                expediente_id=case_id,
                revision=revision,
            )
            if done.get("status") == "delivered":
                return done
            finops_issue = (
                (getattr(self, "finops_handoff", None) or {}).get("finops_issue") or {}
            ).get("number")
            if not finops_issue:
                return {"error": "Falta el issue de FinOps creado por Arquitectura."}
            return self.call(
                self.finops,
                "entregar_a_ingenieria",
                expediente_id=case_id,
                revision=revision,
                repositorio=record["repository"]["full_name"],
                issue_finops=finops_issue,
                asignado=os.getenv("ENGINEERING_GITHUB_LOGIN")
                or (record.get("issue") or {}).get("assignee")
                or "",
            )
        except Exception as error:
            return {"error": f"No se pudo entregar a Ingeniería en GitHub: {error}"}

    @staticmethod
    def _finops_with_codex():
        return os.getenv("FINOPS_ESTIMATOR", "catalog") == "codex"

    def _finops_catalog_view(self, case_id, record, revision):
        """Agent 4 prices the design with the catalog's AWS public rates."""
        handoff = self.call(
            self.architecture,
            "obtener_handoff_finops",
            expediente_id=case_id,
            revision=revision,
        )
        estimate = self.call(
            self.finops,
            "estimar_costos_catalogo",
            expediente_id=case_id,
            revision=revision,
            arquitectura=handoff["architecture"],
        )
        analysis, decided = estimate["analysis"], estimate.get("decision")
        names = sorted(self.finops_costs.documents(case_id, revision))
        groups = [
            {
                "id": "estimate",
                "title": "Estimación de costos",
                "files": ["cost-estimate.md"],
            },
            {
                "id": "lines",
                "title": "Detalle por recurso",
                "files": ["cost-lines.csv", "cost-analysis.json"],
            },
            {
                "id": "excel",
                "title": "Excel de costos",
                "files": ["cost-estimate.xlsx"],
            },
        ]
        result = analysis["budget_result"]
        if decided:
            detail = (
                "Estimación aprobada por FinOps."
                if decided["decision"] == "approved"
                else "FinOps devolvió la estimación a Arquitectura."
            )
        else:
            detail = (
                f"Estimado mensual USD {analysis['monthly_subtotal']} con tarifas "
                f"públicas de AWS ({analysis['region']}). Lista para la decisión de FinOps."
            )
        return {
            "finops": {
                "status": detail,
                "running": False,
                "failed": False,
                "can_retry": False,
                "case_id": case_id,
                "revision": revision,
                "document_names": names,
                "deliverables": self._deliverables(groups, names, False),
                "budget": {
                    "currency": analysis["currency"],
                    "monthly": analysis["monthly_subtotal"],
                    "monthly_budget": analysis["monthly_budget"],
                    "result": result,
                    "status": "ready_for_decision",
                    "coverage": analysis["coverage_percent"],
                    "pending": analysis["pending_resources"],
                },
                "decision": None
                if decided
                else {
                    "revision": revision,
                    "analyst": self._finops_analyst(record),
                    "can_approve": result in ("within_budget", "near_limit"),
                },
                "decided": decided and decided["decision"],
            }
        }

    @staticmethod
    def _engineering_fast():
        return os.getenv("ENGINEERING_MODE", "fast") == "fast"

    def _fast_stages(self, case_id, record, revision, view):
        """Agent 5 writes the IaC in one Codex task; Agent 6 returns the PDF."""
        run = self.fast_engineering.status(case_id, revision)
        if not run:
            package = self.store.get(f"architecture-artifact:{case_id}:{revision}")[
                "package"
            ]
            run = self.fast_engineering.start(
                case_id, revision, record["repository"]["full_name"], package
            )
        files = sorted((run.get("files") or {}).keys())
        checks = run.get("checks") or {}
        validate = (checks.get("validate") or {}).get("status")
        decided = (run.get("decision") or {}).get("decision")
        if run["status"] == "running":
            detail = (
                f"Codex ({run['model']}, {run['effort']}) está escribiendo el Terraform "
                "con los módulos de línea base."
            )
        elif run["status"] == "failed":
            detail = f"Falló la implementación: {run.get('error')}"
        elif decided == "approved":
            pr = run["github"]["pull_request"]
            detail = f"Terraform aprobado e integrado en main con {pr['url']}."
        else:
            detail = (
                f"Terraform listo: {len(files)} archivos, terraform validate "
                f"{'correcto' if validate == 'passed' else 'con errores'}."
            )
        groups = [
            {
                "id": "code",
                "title": "Código Terraform",
                "files": ["infra/*.tf", "infra/*.tfvars"],
            },
            {"id": "docs", "title": "Documentación", "files": ["infra/*.md"]},
        ]
        pr = (run.get("github") or {}).get("pull_request")
        view["engineering"] = {
            "status": detail,
            "running": run["status"] == "running",
            "started_at": run.get("started_at") if run["status"] == "running" else None,
            "failed": run["status"] == "failed",
            "can_retry": run["status"] == "failed",
            "case_id": case_id,
            "revision": revision,
            "document_names": files,
            "deliverables": self._deliverables(
                groups, files, run["status"] == "running"
            ),
            "checks": {
                "local": None,
                "pr": {"state": "merged", "url": pr["url"], "number": pr["number"]}
                if pr
                else None,
            },
            "decision": {
                "revision": revision,
                "architect": (record.get("issue") or {}).get("assignee")
                or "arquitecto",
                "can_approve": validate == "passed",
            }
            if run["status"] == "done" and not decided
            else None,
            "decided": decided,
        }
        view["process_stage"] = 5
        if decided == "approved":
            view["report"] = self._fast_report(case_id, record, revision, run)
            view["process_stage"] = 6
            report_closed = self.store.get(f"report-closed:{case_id}") or {}
            if (report_closed.get("github") or {}).get("status") == "delivered":
                view["process_status"] = "completed"
        return view

    def _closing_summary(self, case_id, revision):
        from app.delivery.executive_pdf import duration
        from app.delivery.metrics import case_metrics

        measured = case_metrics(self.store.metrics(case_id), self.store.clock())
        lead = sum(
            item["lead_time_seconds"] or 0
            for item in measured["phases"]
            if item["phase"] != "report"
        )
        estimate = self.call(
            self.finops,
            "consultar_estimacion_catalogo",
            expediente_id=case_id,
            revision=revision,
        )["analysis"]
        return (
            f"Arquitectura, costos (USD {estimate['monthly_subtotal']}/mes) e "
            f"infraestructura como código entregados en {duration(lead)} de lead time."
        )

    def _fast_report(self, case_id, record, revision, run):
        key = f"report-fast:{case_id}:{revision}"
        if not self.store.get(key):
            from app.delivery.executive_pdf import render

            package = self.store.get(f"architecture-artifact:{case_id}:{revision}")[
                "package"
            ]
            estimate = self.call(
                self.finops,
                "consultar_estimacion_catalogo",
                expediente_id=case_id,
                revision=revision,
            )["analysis"]
            arch = self.call(
                self.architecture, "consultar_entrega_finops", expediente_id=case_id
            )
            eng = self.call(
                self.finops,
                "consultar_entrega_ingenieria",
                expediente_id=case_id,
                revision=revision,
            )
            project = self._current_project() or {}
            from app.delivery.metrics import case_metrics

            self.store.phase(case_id, "stage-6", os.getenv("WORKFLOW_MANAGER_ID", ""))
            session = self.store.start_work(case_id, "stage-6", "report-agent", "agent")
            labels = {
                "discovery": "Agente 1: Preparación",
                "prioritization": "Agente 2: Apertura",
                "architecture": "Agente 3: Arquitectura",
                "finops": "Agente 4: FinOps",
                "engineering": "Agente 5: Ingeniería",
            }
            measured = case_metrics(self.store.metrics(case_id), self.store.clock())
            modes = {
                "discovery": "Agente con humanos: cliente y Engagement Manager",
                "prioritization": "Agente con aprobación de la junta directiva",
                "architecture": "Agente autónomo con aprobación del arquitecto",
                "finops": "Agente autónomo con aprobación de FinOps",
                "engineering": "Agente autónomo con aprobación del arquitecto",
            }
            timings = [
                {
                    "mode": modes[item["phase"]],
                    "label": labels[item["phase"]],
                    "lead": item["lead_time_seconds"],
                    "process": item["process_time_seconds"],
                }
                for item in measured["phases"]
                if item["phase"] in labels
            ]
            pdf = render(
                {
                    "project": project.get("name") or package["project_id"],
                    "company": project.get("company") or "",
                    "region": package["region"],
                    "monthly_cost": estimate["monthly_subtotal"],
                    "monthly_budget": estimate["monthly_budget"],
                    "budget_result": estimate["budget_result"],
                    "stages": [
                        (
                            "1. Agenda y preparación",
                            "Insumos aprobados",
                            "docs/01-discovery/",
                        ),
                        (
                            "2. Apertura",
                            "Aprobado por la junta",
                            record["issue"]["url"],
                        ),
                        (
                            "3. Arquitectura",
                            f"Revisión {revision} aprobada",
                            arch["pull_request"]["url"],
                        ),
                        (
                            "4. FinOps",
                            f"USD {estimate['monthly_subtotal']}/mes",
                            eng["pull_request"]["url"],
                        ),
                        (
                            "5. Ingeniería",
                            "Terraform integrado",
                            run["github"]["pull_request"]["url"],
                        ),
                    ],
                    "resources": [
                        f"{item['resource_id']}: {item['aws_service']}"
                        for item in package["resources"]
                    ],
                    "pending": [
                        f"Sin tarifa en el catálogo: {item}"
                        for item in estimate["pending_resources"]
                    ],
                    "timings": timings,
                }
            )
            self.store.stop_work(session, "report-agent")
            import base64

            self.store.put(
                key,
                "report_fast",
                {"case_id": case_id, "pdf": base64.b64encode(pdf).decode()},
            )
        # Closed only once the approved PDF is in the repository's main branch.
        closed = (
            (self.store.get(f"report-closed:{case_id}") or {}).get("github") or {}
        ).get("status") == "delivered"
        return {
            "status": "Proyecto cerrado e issue del informe cerrado en GitHub."
            if closed
            else "Informe ejecutivo listo en PDF. Apruébalo para cerrar el proyecto.",
            "case_id": case_id,
            "revision": 1,
            "running": False,
            "failed": False,
            "closed": {"summary": self._closing_summary(case_id, revision)}
            if closed
            else None,
            "document_names": ["informe-ejecutivo.pdf"],
            "deliverables": self._deliverables(
                [
                    {
                        "id": "pdf",
                        "title": "Informe ejecutivo",
                        "files": ["informe-ejecutivo.pdf"],
                    }
                ],
                ["informe-ejecutivo.pdf"],
                False,
            ),
            "decision": None
            if closed
            else {
                "revision": 1,
                "manager": os.getenv("WORKFLOW_MANAGER_ID") or "engagement-manager",
                "can_approve": True,
            },
        }

    def _finops_view(self, case_id, record):
        """Once Architecture approves, Agent 4 estimates on its own; FinOps decides."""
        try:
            design = self.call(
                self.architecture, "consultar_arquitectura", expediente_id=case_id
            )["state"]
        except Exception:
            return {}
        run = self.finops_agent.status(case_id)
        if design.get("status") != "ready_for_finops" and not run:
            return {}
        if design.get("status") == "ready_for_finops" and not self._finops_handoff(
            case_id, record
        ):
            return {}
        if not self._finops_with_codex():
            if design.get("status") != "ready_for_finops":
                return {}
            return self._finops_catalog_view(case_id, record, design["revision"])
        revision = design["revision"]
        if not run or (run["revision"] != revision and run["status"] != "running"):
            run = self.finops_agent.start(
                case_id,
                record["repository"]["full_name"],
                revision,
                design["artifact_sha256"],
            )
        revision = run["revision"]
        running = run["status"] == "running"
        failed = run["status"] == "failed"
        document_names = sorted(self.finops_costs.documents(case_id, revision))
        deliverables = []
        for item in FINOPS_DELIVERABLES:
            available = [
                name
                for pattern in item["files"]
                for name in document_names
                if fnmatchcase(name, pattern)
            ]
            deliverables.append(
                {
                    **item,
                    "available_files": available,
                    "status": "done"
                    if available
                    else "running"
                    if running
                    else "pending",
                }
            )
        try:
            analysis = self.finops_costs.result(case_id, revision)["analysis"]
        except ValueError:
            analysis = None
        decided = self.finops_costs.current_decision(case_id, revision)
        if running:
            detail = (
                f"Codex ({run['model']}, {run['effort']}) está cotizando la "
                "arquitectura en AWS Pricing Calculator."
            )
        elif failed:
            detail = self.finops_agent.failure_message(run)
        elif decided:
            detail = (
                "Estimación aprobada por FinOps."
                if decided["decision"] == "approved"
                else "FinOps devolvió la estimación a Arquitectura."
            )
        else:
            detail = "Estimación lista para la decisión del FinOps Analyst."
        budget = None
        if analysis:
            comparison = analysis["budget_comparison"]
            budget = {
                "currency": analysis["currency"],
                "monthly": analysis["verified_monthly_subtotal"],
                "monthly_budget": comparison.get("monthly_budget"),
                "result": analysis["budget_result"],
                "status": analysis["operational_status"],
                "coverage": analysis["coverage"]["resource_coverage_percent"],
                "pending": analysis["coverage"]["pending_resources"],
            }
        return {
            "finops": {
                "status": detail,
                "running": running,
                "failed": failed,
                "can_retry": failed,
                "case_id": case_id,
                "revision": revision,
                "document_names": document_names,
                "deliverables": deliverables,
                "budget": budget,
                "decision": {
                    "revision": revision,
                    "analyst": self._finops_analyst(record),
                    "can_approve": bool(
                        analysis
                        and analysis["operational_status"] == "ready_for_decision"
                        and analysis["coverage"]["complete"]
                        and analysis["budget_result"] in ("within_budget", "near_limit")
                    ),
                }
                if analysis and not decided and not running
                else None,
                "decided": decided and decided["decision"],
            }
        }

    def _later_stages(self, case_id, record):
        view = self._finops_view(case_id, record)
        finops = view.get("finops")
        if finops:
            view["process_stage"] = 4
        if not finops or finops.get("decided") != "approved":
            return view
        handoff = self._engineering_handoff(case_id, record, finops["revision"])
        if handoff.get("status") == "delivered":
            finops["status"] = (
                f"Entregado a Ingeniería: PR {handoff['pull_request']['url']} integrado "
                f"en main, issue de FinOps cerrado e issue {handoff['next_issue']['url']} "
                "creado."
            )
        else:
            finops["status"] = handoff.get("error") or "Integrando costos en main…"
            return view
        if self._engineering_fast():
            self.engineering_issue = handoff["next_issue"]["number"]
            return self._fast_stages(case_id, record, finops["revision"], view)
        engineering = self._engineering_view(case_id, record, finops["revision"])
        view.update(engineering)
        if engineering.get("engineering"):
            view["process_stage"] = 5
        if (engineering.get("engineering") or {}).get("decided") == "approved":
            view.update(self._report_view(case_id))
            if view.get("report"):
                view["process_stage"] = 6
        return view

    @staticmethod
    def _deliverables(groups, names, running):
        result = []
        for item in groups:
            available = [
                n for pattern in item["files"] for n in names if fnmatchcase(n, pattern)
            ]
            result.append(
                {
                    **item,
                    "available_files": list(dict.fromkeys(available)),
                    "status": "done"
                    if available
                    else "running"
                    if running
                    else "pending",
                }
            )
        return result

    def _engineering_view(self, case_id, record, revision):
        """Once FinOps approves, Agent 5 implements on its own; the architect decides."""
        if not self.engineering:
            return {
                "engineering": {
                    "status": self.engineering_error,
                    "failed": True,
                    "case_id": case_id,
                    "revision": revision,
                    "deliverables": [],
                    "document_names": [],
                }
            }
        run = self.engineer.status(case_id)
        if not run:
            run = self.engineer.start(
                case_id, record["repository"]["full_name"], revision
            )
        running = run["status"] == "running"
        failed = run["status"] == "failed"
        intake = self.engineering.case_intake(case_id)
        bundle = self.engineering.get(intake["intake_id"]) if intake else None
        names = (
            sorted(self.engineering.documents(intake["intake_id"])) if intake else []
        )
        runs = (bundle or {}).get("evidence", [])
        publication = (bundle or {}).get("publication")
        release = (bundle or {}).get("release")
        checks = {}
        if runs:
            checks["local"] = runs[0]["reported_status"]
            checks["commit"] = runs[-1]["evidence"]["implementation_commit"]
        if len(runs) > 1:
            checks["ci"] = runs[-1]["reported_status"]
        elif publication:
            checks["ci"] = "pending"
        if publication:
            pull = publication["pull_request"]
            checks["pr"] = {
                "number": pull["number"],
                "url": pull["url"],
                "state": "merged" if release else "open",
            }
        passed = sum(r["reported_status"] == "passed" for r in runs) >= 2
        if running:
            detail = (
                f"Codex ({run['model']}, {run['effort']}) está implementando "
                "Terraform y validándolo en el emulador AWS."
            )
        elif release:
            detail = "Entrega técnica aprobada e integrada."
        elif run["status"] == "changes_requested":
            detail = f"El arquitecto pidió cambios: {run['error']}"
        elif failed:
            detail = self.engineer.failure_message(run)
        else:
            detail = "Entrega técnica lista para la decisión del arquitecto."
        return {
            "engineering": {
                "status": detail,
                "running": running,
                "failed": failed,
                "can_retry": failed or run["status"] == "changes_requested",
                "case_id": case_id,
                "revision": revision,
                "intake_id": intake and intake["intake_id"],
                "document_names": names,
                "deliverables": self._deliverables(
                    ENGINEERING_DELIVERABLES, names, running
                ),
                "checks": checks,
                "decision": {
                    "revision": revision,
                    "architect": record.get("architect"),
                    "can_approve": passed,
                }
                if publication and not release and run["status"] == "done"
                else None,
                "decided": "approved" if release else None,
            }
        }

    def retry_engineering(self, case_id):
        engineering = self.snapshot().get("engineering") or {}
        if not engineering.get("can_retry") or not self.engineer:
            raise ValueError("La implementación no se puede reintentar ahora.")
        run = self.engineer.status(case_id)
        record = self.call(self.opening, "consultar_apertura", expediente_id=case_id)
        self.engineer.start(
            case_id,
            record["repository"]["full_name"],
            run["revision"],
            feedback=(run.get("error") or "")
            if run["status"] == "changes_requested"
            else "",
        )
        return self.snapshot()

    def engineering_decision(self, approve):
        snapshot = self.snapshot()
        if self._engineering_fast():
            engineering = snapshot.get("engineering") or {}
            if not engineering.get("decision"):
                raise ValueError(
                    "La entrega técnica todavía no está lista para decidir."
                )
            self.fast_engineering.decide(
                snapshot["case_id"],
                engineering["revision"],
                approve,
                engineering["decision"]["architect"],
                self.engineering_issue,
                os.getenv("ENGINEERING_GITHUB_LOGIN") or "",
            )
            return self.snapshot()
        engineering = snapshot.get("engineering") or {}
        if not engineering.get("decision"):
            raise ValueError("La entrega técnica todavía no está lista para decidir.")
        if approve:
            # GitHub verifies the architect's exact review before integrating.
            self.engineering_publication.integrate_reviewed(engineering["intake_id"])
        else:
            self.engineer.reject(
                snapshot["case_id"], "El arquitecto no aprobó la entrega técnica."
            )
        return self.snapshot()

    def engineering_documents(self, case_id, revision):
        if self._engineering_fast():
            run = self.fast_engineering.status(case_id, revision) or {}
            return {
                name: content.encode()
                for name, content in (run.get("files") or {}).items()
            }
        if case_id != self._case_id() or not self.engineering:
            return {}
        intake = self.engineering.case_intake(case_id)
        return self.engineering.documents(intake["intake_id"]) if intake else {}

    def _report_view(self, case_id):
        """Agent 6 builds the report itself; the Engagement Manager approves and closes."""
        intake = self.engineering.case_intake(case_id)
        base = {
            "case_id": case_id,
            "revision": 1,
            "deliverables": [],
            "document_names": [],
        }
        if not self.closure:
            return {"report": {**base, "status": self.closure_error, "failed": True}}
        try:
            self.closure.generate(case_id, intake["intake_id"])
            view = self.closure.view(case_id, intake["intake_id"])
        except Exception as error:
            return {
                "report": {
                    **base,
                    "status": f"No se pudo generar el informe: {error}",
                    "failed": True,
                    "can_retry": True,
                }
            }
        names = sorted(self.closure.documents(case_id, intake["intake_id"]))
        status = view["status"]
        presented = view["presentation"]
        detail = {
            "draft": "Informe listo para la decisión del Engagement Manager.",
            "changes_requested": "Se solicitaron ajustes al informe.",
            "approved": "Informe aprobado. Falta registrar la presentación a dirección.",
            "closed": "Proyecto cerrado.",
        }[status]
        if view["partial"]:
            detail += " Pendiente: " + "; ".join(view["blockers"])
        return {
            "report": {
                **base,
                "revision": view["version"],
                "status": detail,
                "document_names": names,
                "deliverables": self._deliverables(REPORT_DELIVERABLES, names, False),
                "partial": view["partial"],
                "metrics": view["metrics"],
                "decision": {
                    "revision": view["version"],
                    "manager": self.closure.review.operator,
                    "can_approve": True,
                }
                if status == "draft"
                else None,
                "presentation_pending": status == "approved" and not view["partial"],
                "closed": {
                    "date": presented["presented_at"][:10],
                    "audience": presented["audience"],
                }
                if presented
                else None,
            }
        }

    def _report_intake(self):
        case_id = self._case_id()
        intake = self.engineering and self.engineering.case_intake(case_id)
        if not self.closure or not intake:
            raise ValueError("El informe ejecutivo no está disponible.")
        return case_id, intake["intake_id"]

    def report_decision(self, approve):
        if self._engineering_fast():
            return self._close_project(approve)
        case_id, intake_id = self._report_intake()
        self.closure.decide(case_id, intake_id, approve)
        return self.snapshot()

    def _close_project(self, approve):
        """Approving the report publishes the PDF to main by PR, closes its issue
        and closes the project. Deterministic and resumable."""
        import base64

        from app.integrations.github_handoff import deliver_stage

        case_id = self._case_id()
        if not approve:
            raise ValueError(
                "Indica los ajustes del informe en el issue antes de cerrarlo."
            )
        key = f"report-closed:{case_id}"
        closed = self.store.get(key) or {}
        if closed.get("github", {}).get("status") == "delivered":
            return self.snapshot()
        record = self.call(self.opening, "consultar_apertura", expediente_id=case_id)
        runs = [
            item
            for item in self.store.list("engineering_fast")
            if item.get("case_id") == case_id and item.get("github")
        ]
        issue = runs[-1]["github"]["next_issue"] if runs else None
        saved = [
            item
            for item in self.store.list("report_fast")
            if item.get("case_id") == case_id and item.get("pdf")
        ]
        if not saved:
            raise ValueError("El informe ejecutivo todavía no está generado.")
        github = deliver_stage(
            repository=record["repository"]["full_name"],
            branch="report/informe-ejecutivo",
            folder="docs/06-executive",
            documents={"informe-ejecutivo.pdf": base64.b64decode(saved[-1]["pdf"])},
            commit_message="docs(informe): informe ejecutivo aprobado",
            pr_title="Informe ejecutivo del proyecto",
            pr_body="Informe ejecutivo aprobado por el Engagement Manager."
            + (f"\n\nCloses #{issue['number']}" if issue else ""),
            close_issue=issue["number"] if issue else None,
            close_comment="Informe ejecutivo aprobado e integrado con {pr}. Proyecto cerrado.",
            next_title=None,
            next_body="",
            record=closed.get("github"),
        )
        self.store.complete_phase(case_id, "stage-6")
        self.store.put(
            key,
            "report_closed",
            {
                "case_id": case_id,
                "issue": issue,
                "github": github,
                "closed_at": closed.get("closed_at") or self.store.clock(),
            },
        )
        return self.snapshot()

    def report_presentation(self, day, audience):
        case_id, intake_id = self._report_intake()
        record = self.call(self.opening, "consultar_apertura", expediente_id=case_id)
        reference = record["repository"].get("html_url") or (
            f"https://github.com/{record['repository']['full_name']}"
        )
        self.closure.present(case_id, intake_id, day, audience, reference)
        return self.snapshot()

    def retry_report(self, case_id):
        return self.snapshot()

    def report_documents(self, case_id, revision):
        if case_id != self._case_id():
            return {}
        if self._engineering_fast():
            import base64

            saved = (
                [item for item in self.store.list("report_fast") if item.get("pdf")]
                if hasattr(self.store, "list")
                else []
            )
            return (
                {"informe-ejecutivo.pdf": base64.b64decode(saved[-1]["pdf"])}
                if saved
                else {}
            )
        try:
            return self.closure.documents(*self._report_intake())
        except (ValueError, LookupError):
            return {}

    @staticmethod
    def _finops_analyst(record):
        return (
            os.getenv("FINOPS_ANALYST_LOGIN")
            or (record or {}).get("finops")
            or "finops-analyst"
        )

    def retry_finops(self, case_id):
        if self.graph.get_state(self.config).values.get("case_id") != case_id:
            raise ValueError("El expediente activo cambió. Actualiza el dashboard.")
        finops = self.snapshot().get("finops") or {}
        if not finops.get("can_retry"):
            raise ValueError(
                "El expediente no tiene una estimación fallida que se pueda reintentar."
            )
        run = self.finops_agent.status(case_id)
        record = self.call(self.opening, "consultar_apertura", expediente_id=case_id)
        self.finops_agent.start(
            case_id,
            record["repository"]["full_name"],
            run["revision"],
            run["artifact_sha256"],
        )
        return self.snapshot()

    def finops_decision(self, approve):
        snapshot = self.snapshot()
        decision = (snapshot.get("finops") or {}).get("decision")
        if not decision:
            raise ValueError("La estimación todavía no está lista para decidir.")
        if not self._finops_with_codex():
            self.call(
                self.finops,
                "decidir_estimacion_catalogo",
                expediente_id=snapshot["case_id"],
                revision=decision["revision"],
                aprobar=approve,
                analista=decision["analyst"],
            )
            return self.snapshot()
        self.call(
            self.finops,
            "registrar_decision_analista",
            expediente_id=snapshot["case_id"],
            revision=decision["revision"],
            aprobar=approve,
            analista=decision["analyst"],
        )
        return self.snapshot()

    def finops_documents(self, case_id, revision):
        if case_id != self._case_id():
            return {}
        return self.finops_costs.documents(case_id, revision)

    def _start_architecture(self, case_id, issue=None, record=None, feedback=""):
        record = record or self.call(
            self.opening, "consultar_apertura", expediente_id=case_id
        )
        issue = issue or record["issue"]
        handoff = self.call(
            self.opening, "obtener_handoff_arquitectura", expediente_id=case_id
        )
        return self.architect.start(
            case_id, record["repository"]["full_name"], issue["url"], handoff, feedback
        )

    def retry_architecture(self, case_id):
        if self.graph.get_state(self.config).values.get("case_id") != case_id:
            raise ValueError("El expediente activo cambió. Actualiza el dashboard.")
        architecture = self.snapshot().get("architecture") or {}
        if not architecture.get("can_retry"):
            raise ValueError(
                "El expediente no tiene una generación fallida que se pueda reintentar."
            )
        run = self.architect.status(case_id) or {}
        feedback = run.get("feedback") or ""
        self._start_architecture(case_id, feedback=feedback)
        return self.snapshot()

    def architecture_decision(self, approve):
        snapshot = self.snapshot()
        decision = (snapshot.get("architecture") or {}).get("decision")
        if not decision:
            raise ValueError("El diseño todavía no está listo para decidir.")
        case_id = snapshot["case_id"]
        verdict = "approve" if approve else "revise"
        feedback = "" if approve else ARCHITECT_CORRECTION
        context = self.store.get(f"architecture-project-context:{case_id}") or {}
        if context.get("contract_version") == "1.3":
            # Entrega 1.3: el agente exige un recibo tipado de la decisión humana.
            self.call(
                self.architecture,
                "registrar_decision_arquitecto",
                expediente_id=case_id,
                recibo={
                    "case_id": case_id,
                    "revision": decision["revision"],
                    "artifact_sha256": decision["artifact_sha256"],
                    "decision": verdict,
                    "feedback": feedback,
                    "architect": decision["architect"],
                    "decided_at": datetime.now(timezone.utc).isoformat(),
                    "confirmation_source": "dashboard",
                    "confirmation_reference": f"dashboard:/rehearsal/architecture/decision:{uuid4()}",
                },
            )
        else:
            self.call(
                self.architecture,
                "revisar_arquitectura",
                expediente_id=case_id,
                revision=decision["revision"],
                artifact_sha256=decision["artifact_sha256"],
                decision=verdict,
                comentarios=feedback,
            )
        if not approve:
            self._start_architecture(snapshot["case_id"], feedback=ARCHITECT_CORRECTION)
        return self.snapshot()

    def architecture_documents(self, case_id, revision):
        if case_id != self._case_id():
            return {}
        artifact = self.store.get(f"architecture-artifact:{case_id}:{revision}") or {}
        documents = dict(artifact.get("documents", {}))
        if "architecture.aws-dac.yaml" in documents:
            documents["architecture.aws-dac.yaml"] = arrange_saved_awsdac(
                documents["architecture.aws-dac.yaml"]
            )
        if "architecture.mmd" in documents:
            documents["architecture.mmd"] = clean_diagram_text(
                documents["architecture.mmd"]
            )
        return documents

    def architecture_diagram(self, case_id, revision):
        return self.architecture_design.revision_diagram(case_id, revision)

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
        status = result_for(
            {
                "members": BOARD_MEMBERS,
                "votes": {k: {"choice": v} for k, v in d["votes"].items()},
            }
        )
        if status != "open":
            # The board's outcome is the only thing Agent 2 receives from this interface.
            started = self.call(self.opening, "iniciar_apertura_guiada")
            d["session"] = started["session_id"]
            self.call(
                self.opening,
                "responder_apertura_guiada",
                sesion_id=d["session"],
                respuesta=case_id,
            )
            self.call(
                self.opening,
                "responder_apertura_guiada",
                sesion_id=d["session"],
                respuesta="sí" if status == "approved" else "no",
            )
        self._save_direction(case_id, d)
        return self.snapshot()

    def _direction_answer(self, case_id, text):
        d = self._direction(case_id)
        if not d.get("session"):
            raise ValueError("La junta todavía no termina de votar.")
        current = self.call(
            self.opening, "consultar_sesion_apertura", sesion_id=d["session"]
        )
        if current["status"] == "step_pending":
            self.call(self.opening, "reanudar_apertura_guiada", sesion_id=d["session"])
        elif current["status"] == "waiting_for_answer":
            self.call(
                self.opening,
                "responder_apertura_guiada",
                sesion_id=d["session"],
                respuesta=text.strip(),
            )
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
        slug = _re.sub(
            r"[^a-z0-9]+", "-", (project.get("name") or "insumos").lower()
        ).strip("-")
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
