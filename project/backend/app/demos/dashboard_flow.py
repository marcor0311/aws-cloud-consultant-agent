"""Rehearse Agent 1, document preparation and Agent 2 on one local case."""

import hashlib
import json
import logging
import re
import subprocess
from typing import TypedDict
from xml.sax.saxutils import escape

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate

from app.core.config import PROJECT_DIR
from app.demos.workflow import (
    calendar_environment,
    finish_meeting,
    register_demo_booking,
)
from app.integrations.langgraph import LangGraphExecution
from app.integrations.opening_documents import OpeningDocuments
from app.persistence.project_opening import ProjectOpeningRepository
from app.preparation.deliveries import PreparationDeliveries
from app.preparation.models import ExecutivePackage
from app.project_opening.conversation import OpeningConversation
from app.project_opening.graph import build_opening_graph
from app.project_opening.service import OpeningService

COMPANY = "Empresa de prueba"
EMAIL = "cliente@dashboard.example"
TITLE = "Descubrimiento de necesidades"
TEMPLATE = PROJECT_DIR / "agents/2. meeting assistant/templates/architecture.md"
LOG = logging.getLogger(__name__)


def draft_rehearsal(state):
    """Use the client's literal statements as needs; leave unclassified facts pending."""
    transcript = state["transcript"]
    needs = [
        line.removeprefix("Cliente: ").strip()
        for line in transcript.splitlines()
        if line.startswith("Cliente: ") and line.removeprefix("Cliente: ").strip()
    ]
    pending = {"text": "Por confirmar", "status": "unknown", "citations": []}
    return ExecutivePackage.model_validate(
        {
            "summary": "Necesidades expresadas en la reunión de prueba.",
            "needs": [
                {
                    "text": need,
                    "status": "confirmed",
                    "citations": [{"source_id": "transcript", "quote": need}],
                }
                for need in needs
            ],
            "requirements": [],
            "budget": pending,
            "timeline": pending,
            "risks": [],
            "open_questions": ["¿Qué presupuesto y plazo aprueba Dirección?"],
            "presentation": [{"title": "Necesidades del cliente", "bullets": needs}],
            "speaker_notes": "",
        }
    ).validate_sources({"transcript": transcript})


class RehearsalGitHub:
    """Deterministic provider receipts, isolated from live GitHub."""

    @staticmethod
    def ensure_repository(record):
        name = f"{record['owner']}/{record['repository_name']}"
        return {
            "url": f"https://github.com/{name}",
            "full_name": name,
            "default_branch": "main",
            "id": record["project_number"],
        }

    @staticmethod
    def publish(record, files):
        manifest = {
            name: hashlib.sha256(data).hexdigest() for name, data in files.items()
        }
        sha = hashlib.sha1(json.dumps(manifest, sort_keys=True).encode()).hexdigest()
        return {"sha": sha, "url": f"{record['repository']['url']}/commit/{sha}"}

    @staticmethod
    def merge_initial_structure(record):
        return {
            "number": 1,
            "url": f"{record['repository']['url']}/pull/1",
            "merged": True,
            "merge_sha": record["commit"]["sha"],
        }

    @staticmethod
    def assign_architecture(record, body, template):
        return {
            "number": 1,
            "url": f"{record['repository']['url']}/issues/1",
            "title": "[Arquitectura] " + record["title"],
            "assignee": record["architect"],
            "assignment_pending": False,
            "body_sha256": hashlib.sha256(body.encode()).hexdigest(),
            "template_sha256": hashlib.sha256(template.encode()).hexdigest(),
        }


class ChatState(TypedDict, total=False):
    stage: str
    access: dict
    proposal: str
    slot: str
    started: float
    case_id: str
    opening_session: str
    confirmation: dict | None
    outcome: str
    reply: str


class ChatInput(TypedDict):
    text: str


class DashboardFlow:
    def __init__(self, runtime, registry, mailbox, url, saver):
        self.runtime, self.store, self.mailbox = runtime, runtime.store, mailbox
        self.client = registry.create(COMPANY, EMAIL)
        self.directory = runtime.settings.mock_dir
        self.documents = OpeningDocuments(self.directory, TEMPLATE, self.store)
        self.env = calendar_environment(runtime, url, mailbox)
        repository = ProjectOpeningRepository(self.store)
        provider = RehearsalGitHub()

        def direction(case_id):
            return repository.get(case_id)["approval_certificate"]

        opening = LangGraphExecution(
            build_opening_graph(
                saver,
                repository,
                provider,
                self.documents.files,
                self.documents.issue,
                direction,
            )
        )
        self.service = OpeningService(
            repository, opening, self.documents.validate, direction
        )
        self.conversation = OpeningConversation(
            self.service, saver, owner="dashboard-rehearsal"
        )
        self.config = {"configurable": {"thread_id": "dashboard-chat"}}

        graph = StateGraph(ChatState, context_schema=ChatInput)
        steps = {
            "schedule": self.schedule,
            "verify": self.verify,
            "slot": self.slot,
            "confirm_slot": self.confirm_slot,
            "meeting": self.meeting,
            "review": self.review,
            "script": self.review_script,
            "direction": self.direction,
            "completed": self.completed,
        }
        for name, step in steps.items():
            graph.add_node(name, step)
            graph.add_edge(name, END)
        graph.add_conditional_edges(
            START, lambda state: state.get("stage", "schedule"), list(steps)
        )
        self.graph = graph.compile(checkpointer=saver)

    def snapshot(self):
        state = self.graph.get_state(self.config).values
        case_id = state.get("case_id")
        mailbox = json.loads(self.mailbox.read_text()) if self.mailbox.exists() else {}
        messages = []
        if EMAIL in mailbox and state.get("stage") == "verify":
            messages.append(
                {"subject": "Código de verificación", "body": mailbox[EMAIL]["code"]}
            )
        booking = self.store.get(f"meeting:{case_id}") if case_id else None
        if booking:
            messages.append(
                {"subject": "Invitación de calendario", "body": booking["start"]}
            )
        status = (self.store.get(f"status:{case_id}") or {}) if case_id else {}
        revision = status.get("revision")
        artifact = (
            self.store.get(f"artifact:{case_id}:{revision}") if revision else None
        )
        return {
            "stage": state.get("stage", "schedule"),
            "reply": state.get(
                "reply", "¿Para qué día y hora querés agendar con Stuart?"
            ),
            "mail": messages,
            "case_id": case_id,
            "status": status.get("status"),
            "confirmation": state.get("confirmation"),
            "outcome": state.get("outcome"),
            "package": artifact["package"] if artifact else None,
            "handoffs": self.store.case_handoffs(case_id) if case_id else [],
            "receipt": self.service.architecture_handoff(case_id)
            if state.get("stage") == "completed"
            and (self.store.get(f"opening:{case_id}") or {}).get("status")
            == "delivered"
            else None,
        }

    def send(self, text):
        self.graph.invoke({}, self.config, context={"text": text.strip()})
        return self.snapshot()

    def calendar(self, state, action, **arguments):
        agent = PROJECT_DIR / "agents/1. calendar assistant"
        result = subprocess.run(
            [str(agent / ".venv/bin/python"), "-m", "demos.dashboard"],
            cwd=agent,
            env=self.env,
            input=json.dumps(
                {"action": action, "access": state.get("access", {}), **arguments}
            ),
            capture_output=True,
            text=True,
            timeout=40,
            check=False,
        )
        if result.returncode:
            LOG.error("Calendar tool %s failed: %s", action, result.stderr)
            raise RuntimeError(
                "Falló la herramienta de agenda. Revisa el servidor local."
            )
        payload = json.loads(result.stdout)
        return payload["result"], payload["access"]

    def schedule(self, state: ChatState, runtime: Runtime[ChatInput]):
        result, access = self.calendar(
            state, "start", client_code=self.client.client_code
        )
        if result["estado"] != "code_sent":
            return {"reply": "No se pudo enviar el código de prueba. Intenta de nuevo."}
        return {
            "stage": "verify",
            "access": access,
            "proposal": runtime.context["text"],
            "started": self.store.clock(),
            "reply": "Envié el código a la bandeja de prueba. Escríbelo aquí para verificar.",
        }

    def verify(self, state: ChatState, runtime: Runtime[ChatInput]):
        text = runtime.context["text"]
        action = "resend" if text.casefold() == "reenviar" else "verify"
        arguments = (
            {"code": (re.search(r"\b\d{6}\b", text) or [text])[0]}
            if action == "verify"
            else {}
        )
        result, access = self.calendar(state, action, **arguments)
        if result["estado"] != "verified":
            return {
                "access": access,
                "reply": (
                    "Código reenviado a la bandeja."
                    if result["estado"] == "code_sent"
                    else "El código no se verificó. Revisa la bandeja o escribe «reenviar»."
                ),
            }
        return self._offer({**state, "access": access}, state["proposal"]) | {
            "access": access
        }

    def _offer(self, state, text):
        result, _ = self.calendar(state, "availability", text=text)
        slot = result.get("horario_solicitado", {}).get("inicio")
        return {
            "stage": "confirm_slot" if slot else "slot",
            "slot": slot or "",
            "reply": (
                f"Disponible el {slot[:10]} a las {slot[11:16]}, hora de Costa Rica. ¿Confirmas?"
                if slot
                else result.get("error")
                or result.get("respuesta_para_decir")
                or "Propón otro día y hora."
            ),
        }

    def slot(self, state: ChatState, runtime: Runtime[ChatInput]):
        return self._offer(state, runtime.context["text"])

    def confirm_slot(self, state: ChatState, runtime: Runtime[ChatInput]):
        text = runtime.context["text"]
        if text.casefold().strip(" .") == "no":
            return {"stage": "slot", "reply": "Propón otro día y hora."}
        if not yes(text):
            return self._offer(state, text)
        booked, _ = self.calendar(state, "book", slot=state["slot"])
        if booked.get("estado") != "agendada":
            return {
                "stage": "slot",
                "reply": booked.get("error", "Propón otro horario."),
            }
        meetings = [
            m
            for m in self.store.list("meeting")
            if m["calendar_event_id"] == booked["evento_id"]
        ]
        if len(meetings) != 1:
            raise RuntimeError("La agenda no devolvió un expediente único.")
        case_id = meetings[0]["case_id"]
        register_demo_booking(
            self.runtime,
            case_id,
            {"project_id": "dashboard", "title": TITLE, "company": COMPANY},
            state["started"],
        )
        self.calendar(state, "close")
        return {
            "stage": "meeting",
            "case_id": case_id,
            "access": {},
            "reply": "Cita agendada. Para simular la reunión, escribe las necesidades del negocio, una por línea.",
        }

    def meeting(self, state: ChatState, runtime: Runtime[ChatInput]):
        case_id = state["case_id"]
        status = self.store.get(f"status:{case_id}") or {}
        if status.get("status") != "awaiting_review":
            statements = [
                line.strip()
                for line in runtime.context["text"].splitlines()
                if line.strip()
            ]
            transcript = "\n".join(f"Cliente: {line}" for line in statements)
            finish_meeting(
                self.runtime,
                case_id,
                {
                    "meeting_start": state["slot"],
                    "transcript": transcript,
                    "contact": "Cliente de prueba",
                },
            )
        return {
            "stage": "review",
            "reply": "Preparé los insumos. Revisa las necesidades y escribe «sí» para aprobar la presentación.",
        }

    def review(self, state: ChatState, runtime: Runtime[ChatInput]):
        if not yes(runtime.context["text"]):
            return {
                "reply": "La presentación sigue pendiente. Escribe «sí» al aprobar."
            }
        case_id = state["case_id"]
        current = self.runtime.service.get(case_id)["state"]
        revision = current["revision"]
        if not current["package"].get("speaker_notes"):
            self._stage_documents(case_id, current)
            self.runtime.service.begin_review(case_id, revision)
            self.runtime.service.review(case_id, revision, "approve")
        return {
            "stage": "script",
            "reply": "Preparé el guion. Revísalo y escribe «sí» para entregar la revisión a Dirección.",
        }

    def _stage_documents(self, case_id, state):
        revision = state["revision"]
        artifact = self.store.get(f"artifact:{case_id}:{revision}")
        package = ExecutivePackage.model_validate(artifact["package"])
        documents = artifact["documents"]
        directory = self.directory / "presentation" / case_id / f"v{revision}"
        directory.mkdir(parents=True, exist_ok=True)
        styles = getSampleStyleSheet()
        for name, text in {
            "resumen.pdf": documents["executive-summary.md"],
            "ficha.pdf": "\n".join(need.text for need in package.needs),
            "presentacion.pdf": documents["presentation.md"],
        }.items():
            paragraphs = [
                Paragraph(escape(line), styles["BodyText"])
                for line in text.splitlines()
                if line
            ]
            SimpleDocTemplate(str(directory / name)).build(paragraphs)
        (directory / "transcripcion.md").write_text(
            state["transcript"], encoding="utf-8"
        )
        (directory / "presentacion.html").write_text(
            '<!doctype html><meta charset="utf-8"><title>Presentación de prueba</title><pre>'
            + escape(documents["presentation.md"])
            + "</pre>",
            encoding="utf-8",
        )
        files = [
            {"name": path.name, "sha256": hashlib.sha256(path.read_bytes()).hexdigest()}
            for path in sorted(directory.iterdir())
        ]
        PreparationDeliveries(self.store).stage(
            case_id, revision, files, source_directory=str(directory)
        )

    def review_script(self, state: ChatState, runtime: Runtime[ChatInput]):
        if not yes(runtime.context["text"]):
            return {"reply": "El guion sigue pendiente. Escribe «sí» al aprobar."}
        case_id = state["case_id"]
        current = self.runtime.service.get(case_id)["state"]
        revision = current["revision"]
        if current["status"] != "ready_for_stage_2":
            self.runtime.service.begin_review(case_id, revision)
            self.runtime.service.review(case_id, revision, "approve")
        self.documents.export_preparation(case_id, revision)
        started = self.conversation.start()
        result = self.conversation.respond(started["session_id"], case_id)
        return {
            "stage": "direction",
            "opening_session": started["session_id"],
            "reply": result["question"],
        }

    def direction(self, state: ChatState, runtime: Runtime[ChatInput]):
        session = state["opening_session"]
        current = self.conversation.inspect(session)
        if current["status"] == "step_pending":
            if runtime.context["text"].casefold() != "reanudar":
                return {"reply": current["next_action"], "confirmation": None}
            result = self.conversation.resume(session)
        else:
            result = self.conversation.respond(session, runtime.context["text"])
        if result["status"] == "waiting_for_answer":
            reply = "\n".join(filter(None, [result.get("error"), result["question"]]))
            return {"reply": reply, "confirmation": result.get("summary")}
        if result["status"] == "step_pending":
            return {"reply": result["next_action"], "confirmation": None}
        return {
            "stage": "completed",
            "outcome": result["status"],
            "confirmation": None,
            "reply": {
                "delivered": "El agente 2 entregó a Arquitectura el expediente de prueba.",
                "rejected": "Se registró el rechazo de Dirección.",
                "cancelled": "Cancelaste la apertura.",
            }.get(result["status"], result["status"]),
        }

    def completed(self, state: ChatState):
        return {"reply": state["reply"]}


def yes(text):
    return text.casefold().strip(" .!¡") in {"sí", "si", "confirmo", "apruebo"}
