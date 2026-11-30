"""Local operator dashboard over the real scheduling and document workflow."""

import re
from uuid import uuid4

from app.demos.dashboard_flow import DashboardFlow, connect_calendar, yes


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
    ):
        self.runtime, self.store, self.portal = runtime, runtime.store, portal
        self.interpret_schedule = interpret_schedule
        self.demo_client = None
        self.activity = None
        self.calendar = connect_calendar(portal, sessions, calendar_env)
        self.config = {"configurable": {"thread_id": f"dashboard-live:{uuid4().hex}"}}
        self.compile(
            saver,
            {
                "identify": self.identify,
                "confirm_client": self.confirm_client,
                "verify": self.verify,
                "slot": self.slot,
                "confirm_slot": self.confirm_slot,
                "meeting": self.meeting,
            },
        )
        if case_id:
            self.runtime.open_preparation(case_id)
            self.graph.update_state(
                self.config, {"stage": "meeting", "case_id": case_id}, as_node="meeting"
            )

    def snapshot(self):
        state = self.graph.get_state(self.config).values
        stage = state.get("stage", "identify")
        case_id = state.get("case_id")
        meeting, status, revision, documents, package = {}, None, None, [], None
        reply = state.get(
            "reply", "Indica el código de cliente registrado para agendar."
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
        process = (self.store.get(f"process:{case_id}") or {}) if case_id else {}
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
            "documents": [{"name": doc["name"]} for doc in documents],
            "handoffs": self.store.case_handoffs(case_id) if case_id else [],
            "mail": [],
            "architects": [],
        }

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
            return self._send_live(text, revision)
        finally:
            self.activity = None

    def _send_live(self, text, revision):
        snapshot = self.snapshot()
        if snapshot["stage"] == "review":
            return self._approve(text, snapshot["case_id"], revision)
        if revision is not None:
            raise ValueError("La revisión cambió. Actualiza el estado del expediente.")
        return super().send(text)

    def vote(self, member, approve):
        raise ValueError("Los votos en vivo se registran en la votación de Slack.")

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
        return result

    def _offer(self, text, known_day=None):
        title = f"Ollama ({self.interpret_schedule.model})"
        self.trace(title, "running", "Interpretando el día y la hora propuestos")
        try:
            proposal = self.interpret_schedule(text, known_day)
        except ValueError:
            self.trace(title, "failed", "No se obtuvo una propuesta de horario válida.")
            raise
        self.trace(
            title,
            "done",
            f"Hora identificada: {proposal.time} (Costa Rica)"
            if proposal.day and proposal.time
            else "Falta confirmar mañana o tarde."
            if proposal.ambiguous_hour
            else "La propuesta requiere más información.",
        )
        if proposal.ambiguous_hour:
            return {
                "stage": "slot",
                "slot": "",
                "proposed_day": proposal.day,
                "proposed_hour": proposal.ambiguous_hour,
                "reply": f"¿A las {proposal.ambiguous_hour.removesuffix(':00')} de la mañana o de la tarde?",
            }
        if not proposal.day or not proposal.time:
            return {
                "stage": "slot",
                "slot": "",
                "proposed_day": proposal.day,
                "proposed_hour": None,
                "reply": "¿A qué hora?"
                if proposal.day
                else "Indica un día y una hora para consultar la disponibilidad.",
            }
        return {
            **self.consult_slot(proposal.day, proposal.time),
            "proposed_day": proposal.day,
            "proposed_hour": None,
        }

    def slot(self, state, runtime):
        text = runtime.context["text"].casefold()
        hour, day = state.get("proposed_hour"), state.get("proposed_day")
        morning = "mañana" in text or re.search(r"\ba\.?\s*m\b", text)
        afternoon = re.search(r"tarde|noche|\bp\.?\s*m\b", text)
        if hour and day and bool(morning) != bool(afternoon):
            # Answer to "¿de la mañana o de la tarde?": no need to ask the model.
            hours, minutes = hour.split(":")
            clock = int(hours) % 12 + (12 if afternoon else 0)
            return {
                **self.consult_slot(day, f"{clock:02d}:{minutes}"),
                "proposed_day": day,
                "proposed_hour": None,
            }
        return super().slot(state, runtime)

    def confirm_slot(self, state, runtime):
        text = runtime.context["text"]
        if not yes(text):
            if text.casefold().strip(" .") == "no":
                return {"stage": "slot", "reply": "Propón otro día y hora."}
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
                "reply": booked.get("error", "Propón otro horario."),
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
            "reply": "Cita agendada en Google Calendar. Abre el enlace de Meet y activa la captura de la transcripción. El worker preparará los documentos al recibirla.",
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

    def document(self, name):
        case_id = self.graph.get_state(self.config).values.get("case_id")
        if case_id:
            current = self.runtime.open_preparation(case_id)
            return next(
                (doc for doc in current.get("documents", []) if doc["name"] == name),
                None,
            )
        return None
