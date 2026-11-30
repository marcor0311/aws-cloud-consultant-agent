"""Rehearse Agent 1, document preparation and Agent 2 on one local case."""

import json
import re
from typing import Annotated, TypedDict

from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from mcp.client import Client
from mcp.client.stdio import StdioServerParameters

from app.core.config import PROJECT_DIR
from app.demos.workflow import (
    finish_meeting,
    register_demo_booking,
)
from app.integrations.langgraph import LangGraphExecution
from app.integrations.opening_documents import OpeningDocuments
from app.integrations.opening_preview import PreviewGitHub
from app.mcp_server import create_server as preparation_server
from app.persistence.project_opening import ProjectOpeningRepository
from app.preparation.models import ExecutivePackage
from app.project_opening.board import result_for
from app.project_opening.conversation import OpeningConversation
from app.project_opening.graph import build_opening_graph
from app.project_opening.mcp import create_server as opening_server
from app.project_opening.service import OpeningService

_DAYS = ("lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo")
_MONTHS = (
    "enero",
    "febrero",
    "marzo",
    "abril",
    "mayo",
    "junio",
    "julio",
    "agosto",
    "septiembre",
    "octubre",
    "noviembre",
    "diciembre",
)


def _clock_12h(iso: str) -> str:
    """'2026-12-01T14:00…' -> '2:00pm'."""
    hour, minute = int(iso[11:13]), iso[14:16]
    return f"{hour % 12 or 12}:{minute}{'am' if hour < 12 else 'pm'}"


def _spoken_day(iso: str) -> str:
    """'2026-12-01T10:00…' -> 'martes 1 de diciembre'."""
    from datetime import date

    day = date.fromisoformat(iso[:10])
    return f"{_DAYS[day.weekday()]} {day.day} de {_MONTHS[day.month - 1]}"


COMPANY = "Empresa de prueba"
EMAIL = "cliente@dashboard.example"
TITLE = "Descubrimiento de necesidades"
TEMPLATE = PROJECT_DIR / "agents/2. meeting assistant/templates/architecture.md"
ARCHITECTS = {
    "arquitecto-demo": "Alex Rivera",
    "arquitecta-demo": "Daniela Mora",
}
BOARD_MEMBERS = {
    "chair": "Presidencia",
    "finance": "Finanzas",
    "operations": "Operaciones",
    "technology": "Tecnología",
}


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


def add_history(current, update):
    """Append chat lines; {"replace": [...]} rewrites the transcript."""
    if isinstance(update, dict) and "replace" in update:
        return list(update["replace"])
    return (current or []) + list(update or [])


class ChatState(TypedDict, total=False):
    stage: str
    client_code: str
    slot: str
    meet_url: str
    proposed_day: str | None
    pending_time: str | None
    started: float
    case_id: str
    opening_session: str
    opening_field: str
    votes: dict
    confirmation: dict | None
    outcome: str
    reply: str
    # Chat transcript, kept in the checkpoint so a restart shows the whole demo.
    history: Annotated[list, add_history]


class ChatInput(TypedDict, total=False):
    text: str
    vote: tuple[str, bool]


def connect_calendar(portal, sessions, calendar_env):
    agent = PROJECT_DIR / "agents/1. calendar assistant"
    calendar = StdioServerParameters(
        command=str(agent / ".venv/bin/python"),
        args=["-m", "src.tools.calendar_mcp"],
        cwd=agent,
        env=calendar_env,
    )
    return sessions.enter_context(
        portal.wrap_async_context_manager(Client(calendar, mode="legacy"))
    )


class DashboardFlow:
    def __init__(
        self, runtime, registry, mailbox, saver, portal, sessions, calendar_env
    ):
        self.runtime, self.store, self.mailbox = runtime, runtime.store, mailbox
        self.client = registry.create(COMPANY, EMAIL)
        self.directory = runtime.settings.mock_dir
        self.documents = OpeningDocuments(self.directory, TEMPLATE, self.store)
        self.portal = portal
        self.calendar = connect_calendar(portal, sessions, calendar_env)
        self.preparation = sessions.enter_context(
            portal.wrap_async_context_manager(
                Client(preparation_server(runtime.service, runtime), mode="legacy")
            )
        )
        repository = ProjectOpeningRepository(self.store)
        self.preview = self.directory / "github-preview"
        provider = PreviewGitHub(self.preview, handoff_contract=True)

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
        service = OpeningService(
            repository, opening, self.documents.validate, direction
        )
        conversation = OpeningConversation(
            service,
            saver,
            owner="dashboard-rehearsal",
            find_user=lambda username: username if username in ARCHITECTS else None,
        )
        self.opening = sessions.enter_context(
            portal.wrap_async_context_manager(
                Client(
                    opening_server(service, conversation=conversation), mode="legacy"
                )
            )
        )
        self.config = {"configurable": {"thread_id": "dashboard-chat"}}

        steps = {
            "identify": self.identify,
            "confirm_client": self.confirm_client,
            "verify": self.verify,
            "slot": self.slot,
            "confirm_slot": self.confirm_slot,
            "meeting": self.meeting,
            "review": self.review,
            "script": self.review_script,
            "board": self.board,
            "direction": self.direction,
            "completed": self.completed,
        }
        self.compile(saver, steps)

    def compile(self, saver, steps):
        graph = StateGraph(ChatState, context_schema=ChatInput)
        for name, step in steps.items():
            graph.add_node(name, step)
            graph.add_edge(name, END)
        graph.add_conditional_edges(
            START, lambda state: state.get("stage", "identify"), list(steps)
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
        receipt = (
            self.call(
                self.opening, "obtener_handoff_arquitectura", expediente_id=case_id
            )
            if state.get("outcome") == "delivered"
            else None
        )
        return {
            "stage": state.get("stage", "identify"),
            "reply": state.get(
                "reply", "Indica tu código de cliente para agendar con Stuart."
            ),
            "demo_client_code": self.client.client_code,
            "mail": messages,
            "case_id": case_id,
            "status": status.get("status"),
            "confirmation": state.get("confirmation"),
            "outcome": state.get("outcome"),
            "package": artifact["package"] if artifact else None,
            "revision": revision,
            "board": [
                {
                    "id": key,
                    "name": name,
                    "choice": state["votes"].get(key, {}).get("choice"),
                }
                for key, name in BOARD_MEMBERS.items()
            ]
            if "votes" in state
            else None,
            "architects": [
                {"login": login, "name": name} for login, name in ARCHITECTS.items()
            ]
            if state.get("opening_field") == "architect"
            else [],
            "handoffs": self.store.case_handoffs(case_id) if case_id else [],
            "receipt": receipt,
            "issue_body": (self.preview / "architecture-issue.md").read_text(
                encoding="utf-8"
            )
            if receipt
            else None,
        }

    def send(self, text):
        if self.graph.get_state(self.config).values.get("stage") == "board":
            raise ValueError("Registra cada voto desde el panel de la junta.")
        self.graph.invoke({}, self.config, context={"text": text.strip()})
        return self.snapshot()

    def vote(self, member, approve):
        if self.graph.get_state(self.config).values.get("stage") != "board":
            raise ValueError("La junta de prueba no está esperando votos.")
        self.graph.invoke({}, self.config, context={"vote": (member, approve)})
        return self.snapshot()

    def call(self, client, tool, **arguments):
        result = self.portal.call(client.call_tool, tool, arguments, 40)
        if result.is_error:
            raise ValueError(result.content[0].text)
        if result.structured_content is not None:
            return result.structured_content
        return json.loads(result.content[0].text)

    def identify(self, state: ChatState, runtime: Runtime[ChatInput]):
        result = self.call(
            self.calendar,
            "preparar_confirmacion_cliente",
            codigo_transcrito=runtime.context["text"],
        )
        code = result["codigo_normalizado"]
        return {
            "stage": "confirm_client" if code else "identify",
            "client_code": code,
            "reply": result["respuesta_para_decir"],
        }

    def confirm_client(self, state: ChatState, runtime: Runtime[ChatInput]):
        if not yes(runtime.context["text"]):
            if runtime.context["text"].casefold().strip(" .") == "no":
                return {
                    "stage": "identify",
                    "reply": "Vuelve a indicar tu código de cliente.",
                }
            return self.identify(state, runtime)
        result = self.call(
            self.calendar,
            "iniciar_verificacion_cliente",
            codigo_cliente=state["client_code"],
        )
        if result["estado"] != "code_sent":
            return {
                "stage": "identify",
                "reply": "No se pudo enviar el código. Indica el código del cliente de prueba.",
            }
        return {
            "stage": "verify",
            "started": self.store.clock(),
            "reply": "Envié el código a la bandeja de prueba. Escríbelo aquí para verificar.",
        }

    def verify(self, state: ChatState, runtime: Runtime[ChatInput]):
        text = runtime.context["text"]
        result = (
            self.call(self.calendar, "reenviar_codigo_correo")
            if text.casefold() == "reenviar"
            else self.call(
                self.calendar,
                "validar_codigo_correo",
                codigo=(re.search(r"\b\d{6}\b", text) or [text])[0],
            )
        )
        if result["estado"] != "verified":
            return {
                "reply": (
                    "Código reenviado a la bandeja."
                    if result["estado"] == "code_sent"
                    else "El código no se verificó. Revisa la bandeja o escribe «reenviar»."
                ),
            }
        return {
            "stage": "slot",
            "reply": "Correo verificado. ¿Qué día y hora te sirven?",
        }

    def _offer(self, text, known_day=None):
        match = re.search(
            r"(?P<day>\d{4}-\d{2}-\d{2}|\d{1,2}/\d{1,2}(?:/\d{4})?|"
            r"\d{1,2} de [a-záéíóú]+(?: de \d{4})?|(?:pasado )?mañana|hoy|"
            r"lunes|martes|miércoles|jueves|viernes|sábado|domingo)"
            r"\s+(?:que viene\s+)?(?:a las?\s+)?(?P<time>.+)",
            text,
            re.IGNORECASE,
        )
        if not match:
            return {
                "reply": "¿Qué día y a qué hora le gustaría? Por ejemplo, «el lunes a las 10:30»."
            }
        return self.consult_slot(match["day"], match["time"].strip().rstrip("?!.,"))

    def consult_slot(self, day, time):
        result = self.call(
            self.calendar,
            "consultar_horarios",
            fecha_solicitada=day,
            hora_solicitada=time,
        )
        slot = result.get("horario_solicitado", {}).get("inicio")
        return {
            "stage": "confirm_slot" if slot else "slot",
            "slot": slot or "",
            # The MCP asks morning or afternoon; keep the hour for the answer.
            "pending_time": time if result.get("estado") == "hora_ambigua" else None,
            "reply": (
                f"Perfecto! Tengo libre el {_spoken_day(slot)} a las {_clock_12h(slot)}, hora de Costa Rica. Se lo reservo?"
                if slot
                else result.get("error")
                or result.get("respuesta_para_decir")
                or "Esa no me calza. ¿Qué otro día u hora le queda bien?"
            ),
        }

    def slot(self, state: ChatState, runtime: Runtime[ChatInput]):
        return self._offer(runtime.context["text"], state.get("proposed_day"))

    def confirm_slot(self, state: ChatState, runtime: Runtime[ChatInput]):
        text = runtime.context["text"]
        if text.casefold().strip(" .") == "no":
            return {
                "stage": "slot",
                "reply": "Claro, sin problema. ¿Qué otro día u hora le queda mejor?",
            }
        if not yes(text):
            return self._offer(text)
        booked = self.call(
            self.calendar,
            "agendar_reunion",
            inicio=state["slot"],
            nombre="Cliente de prueba",
            tema="Descubrimiento",
        )
        if booked.get("estado") != "agendada":
            return {
                "stage": "slot",
                "reply": booked.get(
                    "error", "Uy, ese espacio no me quedó libre. ¿Le busco otra hora?"
                ),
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
        return {
            "stage": "meeting",
            "case_id": case_id,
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
        text = runtime.context["text"]
        case_id = state["case_id"]
        current = self.call(
            self.preparation, "consultar_preparacion", expediente_id=case_id
        )["state"]
        revision = current["revision"]
        if not yes(text):
            return self.edit_review(case_id, revision, "summary", text)
        if not current["package"].get("speaker_notes"):
            self.call(
                self.preparation,
                "generar_archivos_presentacion",
                expediente_id=case_id,
                revision=revision,
            )
            self.approve_review(case_id, revision)
        return {
            "stage": "script",
            "reply": "Preparé el guion. Revísalo y escribe «sí» para entregar la revisión a Dirección.",
        }

    def approve_review(self, case_id, revision):
        self.call(
            self.preparation,
            "comenzar_revision",
            expediente_id=case_id,
            revision=revision,
        )
        self.call(
            self.preparation,
            "revisar_preparacion",
            expediente_id=case_id,
            revision=revision,
            decision="approve",
        )

    def edit_review(self, case_id, revision, field, text):
        if text.casefold().strip(" .") == "no":
            target = "resumen" if field == "summary" else "guion"
            return {
                "reply": f"La revisión sigue pendiente. Escribe el {target} revisado."
            }
        self.call(
            self.preparation,
            "actualizar_insumos",
            expediente_id=case_id,
            revision=revision,
            cambios={field: text},
        )
        return {
            "reply": "Guardé el ajuste. Revisa los insumos actualizados antes de aprobar."
        }

    def review_script(self, state: ChatState, runtime: Runtime[ChatInput]):
        text = runtime.context["text"]
        case_id = state["case_id"]
        current = self.call(
            self.preparation, "consultar_preparacion", expediente_id=case_id
        )["state"]
        revision = current["revision"]
        if not yes(text):
            return self.edit_review(case_id, revision, "speaker_notes", text)
        if current["status"] != "ready_for_stage_2":
            self.approve_review(case_id, revision)
        self.call(
            self.preparation,
            "exportar_paquete_aprobado",
            expediente_id=case_id,
            revision=revision,
            directorio=str(self.directory),
        )
        started = self.call(self.opening, "iniciar_apertura_guiada")
        self.call(
            self.opening,
            "responder_apertura_guiada",
            sesion_id=started["session_id"],
            respuesta=case_id,
        )
        return {
            "stage": "board",
            "opening_session": started["session_id"],
            "votes": {},
            "reply": "Dirección recibió los insumos aprobados. Registra el voto de cada integrante de la junta de prueba.",
        }

    def board(self, state: ChatState, runtime: Runtime[ChatInput]):
        member, approve = runtime.context["vote"]
        if member not in BOARD_MEMBERS:
            raise ValueError("El integrante no pertenece a la junta de prueba.")
        choice = "approve" if approve else "reject"
        votes = state["votes"]
        if member in votes:
            if votes[member]["choice"] != choice:
                raise ValueError("El voto de ese integrante ya quedó registrado.")
            return {"reply": state["reply"]}
        votes = {**votes, member: {"choice": choice}}
        status = result_for({"members": BOARD_MEMBERS, "votes": votes})
        if status == "open":
            return {
                "votes": votes,
                "reply": f"Votos registrados: {len(votes)} de {len(BOARD_MEMBERS)}.",
            }
        result = self.call(
            self.opening,
            "responder_apertura_guiada",
            sesion_id=state["opening_session"],
            respuesta="sí" if status == "approved" else "no",
        )
        return {"stage": "direction", "votes": votes, **self.direction_result(result)}

    def direction(self, state: ChatState, runtime: Runtime[ChatInput]):
        session = state["opening_session"]
        current = self.call(
            self.opening, "consultar_sesion_apertura", sesion_id=session
        )
        if current["status"] == "step_pending":
            if runtime.context["text"].casefold() != "reanudar":
                return {"reply": current["next_action"], "confirmation": None}
            result = self.call(
                self.opening, "reanudar_apertura_guiada", sesion_id=session
            )
        else:
            result = self.call(
                self.opening,
                "responder_apertura_guiada",
                sesion_id=session,
                respuesta=runtime.context["text"],
            )
        return self.direction_result(result)

    @staticmethod
    def direction_result(result):
        if result["status"] == "waiting_for_answer":
            reply = "\n".join(filter(None, [result.get("error"), result["question"]]))
            return {
                "reply": reply,
                "opening_field": result.get("field", ""),
                "confirmation": result.get("summary"),
            }
        if result["status"] == "step_pending":
            return {
                "reply": result["next_action"],
                "opening_field": "",
                "confirmation": None,
            }
        return {
            "stage": "completed",
            "opening_field": "",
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
