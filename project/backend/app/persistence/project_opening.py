"""Project queue and decision records in the existing workflow database."""

import hashlib
import json

from app.core.architecture_delivery import ArchitectureProjectDelivery
from app.integrations.board_documents import board_documents
from app.integrations.opening_documents import delivery_manifest
from app.preparation.deliveries import files_digest
from app.project_opening.models import PlanChanged, project_identity, slug


class ProjectOpeningRepository:
    def __init__(self, store):
        self.store = store

    def get(self, case_id):
        record = self.store.get(f"opening:{case_id}")
        if record is None:
            raise ValueError("Proyecto no registrado en la cola.")
        queue = self.store.get("opening-registry:queue") or {"cases": []}
        if case_id in queue["cases"]:
            record = {**record, "queue_position": queue["cases"].index(case_id) + 1}
        return record

    def lock(self, key):
        return self.store.lock(f"opening:{key}")

    def work(self, case_id):
        return self.store.work(case_id, "project-opening", "meeting-assistant")

    def preparation_delivery(self, case_id, files):
        status = self.store.get(f"status:{case_id}")
        if not status or status["status"] != "ready_for_stage_2":
            raise ValueError("Falta la entrega aprobada y persistida del agente 1.")
        revision = status["revision"]
        manifest = self.store.get(f"artifact-files:{case_id}:{revision}")
        handoff = self.store.handoff(f"{case_id}:stage-1:stage-2:v{revision}")
        if (
            not manifest
            or not handoff
            or manifest["files_sha256"] != files_digest(files)
            or manifest["artifact_sha256"] != handoff["artifact_sha256"]
            or handoff["to_actor"]
            not in {"meeting-assistant", "executive-direction-agent"}
        ):
            raise ValueError(
                "Los insumos no corresponden a la entrega aprobada del agente 1."
            )
        return {
            "handoff_id": handoff["id"],
            "revision": revision,
            "artifact_sha256": manifest["artifact_sha256"],
            "files_sha256": manifest["files_sha256"],
        }

    def _accept_incoming(self, handoff_id):
        incoming = self.store.handoff(handoff_id)
        return self.store.accept_handoff(
            incoming["id"],
            "meeting-assistant",
            acting_for=incoming["to_actor"]
            if incoming["to_actor"] != "meeting-assistant"
            else None,
        )

    def direction_decision(self, case_id):
        return self.store.get("opening-decision:" + case_id)

    def start_direction(self, case_id):
        """Stage-2 Lead Time starts when agent 1's approved delivery reached Direction."""
        key = f"phase:{case_id}:stage-2"
        status = self.store.get(f"status:{case_id}") or {}
        handoff = self.store.handoff(
            f"{case_id}:stage-1:stage-2:v{status.get('revision')}"
        )
        if self.store.get(key) or not handoff:
            return
        self.store.put(
            key,
            "phase",
            {
                "case_id": case_id,
                "phase": "stage-2",
                "accepted_at": handoff["created_at"],
                "completed_at": None,
                "manager_id": "meeting-assistant",
                "issue_url": "",
            },
        )

    def finish_direction(self, case_id):
        self.store.complete_phase(case_id, "stage-2")

    def reject(self, case_id, actor, session_id):
        """Record Direction's rejection once; the project then leaves Agent 2's flow."""
        with self.lock("registry"):
            if self.store.get(f"opening:{case_id}"):
                raise ValueError("El proyecto ya tiene una apertura aprobada.")
            previous = self.direction_decision(case_id)
            if previous:
                if previous.get("decision") != "rejected":
                    raise ValueError(
                        "El proyecto ya tiene una decisión de apertura distinta."
                    )
                return previous
            status = self.store.get(f"status:{case_id}") or {}
            manifest = self.store.get(
                f"artifact-files:{case_id}:{status.get('revision')}"
            )
            if not manifest:
                raise ValueError("Falta la entrega aprobada y persistida del agente 1.")
            source = self.preparation_delivery(case_id, manifest["files"])
            receipt = self._accept_incoming(source["handoff_id"])
            record = {
                "case_id": case_id,
                "decision": "rejected",
                "actor": actor,
                "recorded_at": self.store.clock(),
                "session_id": session_id,
                **source,
                "accepted_at": receipt["accepted_at"],
            }
            self.store.put("opening-decision:" + case_id, "opening-decision", record)
            self.store.event(
                "opening-rejected:" + case_id,
                case_id,
                "opening.rejected",
                {"actor": actor, "session_id": session_id, **source},
            )
        self.start_direction(case_id)
        self.finish_direction(case_id)
        return record

    def metrics(self, case_id):
        """Lead Time and Process Time of Direction and of the GitHub opening."""
        recorded = self.store.metrics(case_id)
        return {
            "case_id": case_id,
            "decision": (self.direction_decision(case_id) or {}).get("decision"),
            "phases": [
                phase
                for phase in recorded["phases"]
                if phase["phase"] in {"stage-2", "project-opening"}
            ],
            "handoffs": [
                handoff
                for handoff in recorded["handoffs"]
                if "stage-2" in {handoff["from_phase"], handoff["to_phase"]}
                or handoff["from_phase"] == "project-opening"
            ],
            "coverage": recorded["phases"][0]["coverage"]
            if recorded["phases"]
            else "recorded_intervals_only",
        }

    def accept_preparation(self, record, source):
        receipt = self._accept_incoming(source["handoff_id"])
        result = self.update(
            record["case_id"],
            incoming_preparation={
                **source,
                "accepted_at": receipt["accepted_at"],
                "accepted_by": receipt["accepted_by"],
            },
        )
        self.store.event(
            "opening-source:" + record["case_id"],
            record["case_id"],
            "opening.preparation_received",
            {**source, "consumer_agent": "meeting-assistant"},
        )
        return result

    def validate_preparation(self, record):
        expected = self.preparation_delivery(record["case_id"], record["files"])
        received = record.get("incoming_preparation") or {}
        if (
            any(received.get(key) != value for key, value in expected.items())
            or not self.store.handoff(expected["handoff_id"])["accepted_at"]
        ):
            raise ValueError("El agente 2 todavía no recibió la entrega del agente 1.")

    def reserve(self, request, expected=None):
        """Reserve the number and queue position against the confirmed plan."""
        with self.lock("registry"):
            if (self.direction_decision(request.case_id) or {}).get(
                "decision"
            ) == "rejected":
                raise ValueError("El proyecto fue rechazado en Dirección.")
            previous = self.store.get(f"opening:{request.case_id}")
            if previous:
                if previous["request_sha256"] != request.fingerprint():
                    raise ValueError("El expediente ya tiene otra decisión aprobada.")
                return previous
            queue = self.store.get("opening-registry:queue") or {"cases": []}
            counter_key = f"opening-number:{slug(request.company)}"
            counter = self.store.get(counter_key) or {"last": 0}
            number = counter["last"] + 1
            if expected and (
                expected["project_number"] != number
                or expected["queue"] != queue["cases"]
            ):
                raise PlanChanged(
                    "Cambiaron la numeración o la cola desde el resumen confirmado."
                )
            identity = project_identity(request.company, number, request.project_name)
            if request.queue_position > len(queue["cases"]) + 1:
                raise ValueError("La posición debe estar dentro de la cola actual.")
            cases = list(queue["cases"])
            cases.insert(request.queue_position - 1, request.case_id)
            record = {
                **request.model_dump(mode="json"),
                **identity,
                "project_number": number,
                "request_sha256": request.fingerprint(),
                "approved_at": self.store.clock(),
                "requested_queue_position": request.queue_position,
                "status": "queued",
                "repository": None,
                "commit": None,
                "issue": None,
            }
            approval = {
                "kind": "direction_decision",
                "id": request.case_id,
                "actor": request.approved_by,
                "reference": request.approval_reference,
                "approved_at": record["approved_at"],
                "request_sha256": request.fingerprint(),
            }
            approval["digest"] = hashlib.sha256(
                json.dumps(approval, sort_keys=True).encode()
            ).hexdigest()
            record["approval_certificate"] = approval
            with self.store.engine.begin() as db:
                self.store.put_in(db, counter_key, "opening-number", {"last": number})
                self.store.put_in(
                    db, "opening-registry:queue", "opening-queue", {"cases": cases}
                )
                self.store.put_in(db, f"opening:{request.case_id}", "opening", record)
            self.store.phase(request.case_id, "project-opening", request.approved_by)
            self.store.event(
                f"opening-approved:{request.case_id}",
                request.case_id,
                "opening.approved",
                {"request_sha256": request.fingerprint(), "actor": request.approved_by},
            )
            return record

    def accept_board(self, case_id, certificate):
        if certificate.get("kind") == "direction_decision":
            stored = self.get(case_id).get("approval_certificate") or {}
            if stored.get("digest") != certificate.get("digest"):
                raise ValueError(
                    "La aprobación de dirección no coincide con el expediente."
                )
            self.store.event(
                "opening-direction-accepted:" + case_id,
                case_id,
                "opening.direction_approval_accepted",
                {"digest": certificate["digest"], "actor": certificate["actor"]},
            )
            return
        handoff_id = "board:" + certificate["id"] + ":decision"
        handoff = self.store.handoff(handoff_id)
        if not handoff or handoff["artifact_sha256"] != certificate["digest"]:
            raise ValueError("Falta la entrega persistida del acta de junta.")
        self.store.accept_handoff(handoff_id, "meeting-assistant")

    def queue(self):
        queue = self.store.get("opening-registry:queue") or {"cases": []}
        return [
            {**self.get(case), "queue_position": i}
            for i, case in enumerate(queue["cases"], 1)
        ]

    def audit(self, case_id):
        record = self.get(case_id)
        status = self.store.get(f"status:{case_id}")
        manifest = (
            self.store.get(f"artifact-files:{case_id}:{status['revision']}")
            if status
            else None
        )
        source = self.store.get(f"local-transcript:{case_id}")
        current_board = self.store.get("board-current:" + case_id)
        ballot = (
            self.store.get("board-ballot:" + current_board["id"])
            if current_board
            else None
        )
        return {
            "case_id": case_id,
            "database": self.store.engine.dialect.name,
            "opening_status": record["status"],
            "queue_position": record["queue_position"],
            "architect": record["architect"],
            "preparation": status,
            "source": {
                k: source[k]
                for k in (
                    "source_id",
                    "provenance",
                    "recorded_at",
                    "historical_occurred_at",
                )
            }
            if source
            else None,
            "files_manifest": manifest,
            "incoming_preparation": record.get("incoming_preparation"),
            "board": {
                "status": ballot["status"],
                "votes": len(ballot["votes"]),
                "members": len(ballot["members"]),
                "is_simulated": ballot["is_simulated"],
            }
            if ballot
            else None,
            "process": self.store.get(f"process:{case_id}"),
            "board_workflow_delivery": self.store.job(
                f"board-rejection:{ballot['id']}:{ballot['certificate']['digest']}"
            )
            if ballot
            and ballot.get("certificate")
            and ballot["status"] == "not_approved"
            else None,
            "handoffs": self.store.case_handoffs(case_id),
            "events": self.store.case_events(case_id),
        }

    def architecture_delivery(self, case_id):
        """Build the immutable Agent 2 -> Agent 3 transport from persisted receipts."""
        record = self.get(case_id)
        if record["status"] != "delivered":
            raise ValueError("La apertura todavía no fue entregada a Arquitectura.")
        required = ("repository", "commit", "pull_request", "issue", "board_approval")
        if any(not record.get(key) for key in required):
            raise ValueError("La apertura no conserva todos los recibos requeridos.")
        if not record["pull_request"].get("merged"):
            raise ValueError("La estructura inicial todavía no fue integrada.")

        incoming = record.get("incoming_preparation") or {}
        manifest = self.store.get(
            f"artifact-files:{case_id}:{incoming.get('revision')}"
        )
        if not manifest:
            raise ValueError("Falta el manifiesto aprobado del agente 1.")
        manifest_bytes = delivery_manifest(manifest)
        manifest_in_commit = bool(manifest.get("bundle_path"))
        inputs = [
            {
                "path": "docs/01-discovery/" + item["name"],
                "sha256": item["sha256"],
                "media_type": {
                    ".pdf": "application/pdf",
                    ".html": "text/html",
                    ".md": "text/markdown",
                }["." + item["name"].rsplit(".", 1)[-1].lower()],
            }
            for item in record["files"]
        ]

        decision = record["board_approval"]
        if decision.get("kind") == "direction_decision":
            approval = {**decision, "simulated": False}
        else:
            documents = board_documents(decision)
            path = f"docs/02-board/acta-junta-{decision['id']}.json"
            data = documents[path]
            inputs.append(
                {
                    "path": path,
                    "sha256": hashlib.sha256(data).hexdigest(),
                    "media_type": "application/json",
                }
            )
            approval = {
                "kind": "board_record",
                "id": decision["id"],
                "request_sha256": decision["request_sha256"],
                "digest": decision["digest"],
                "status": decision["status"],
                "closed_at": decision["closed_at"],
                "review_url": decision["review_url"],
                "simulated": decision["is_simulated"],
                "document_path": path,
                "document_sha256": hashlib.sha256(data).hexdigest(),
                "signature_verification": "declared_by_source",
            }

        handoff = next(
            (
                item
                for item in self.store.case_handoffs(case_id)
                if item["from_phase"] == "project-opening"
                and item["to_phase"] == "architecture"
                and item["artifact_sha256"] == decision["digest"]
            ),
            None,
        )
        if not handoff:
            raise ValueError("Falta el handoff persistido hacia Arquitectura.")
        payload = {
            "contract_version": "1.3",
            "source_stage": 2,
            "case_id": case_id,
            "project_id": record["repository_name"],
            "request_sha256": record["request_sha256"],
            "architect": record["architect"],
            "repository": record["repository"],
            "published_commit": record["commit"],
            "initial_pull_request": record["pull_request"],
            "architecture_issue": record["issue"],
            "approved_package": {
                "revision": manifest["revision"],
                "artifact_sha256": manifest["artifact_sha256"],
                "files_sha256": manifest["files_sha256"],
                "path": "docs/01-discovery/manifest.json"
                if manifest_in_commit
                else None,
                "sha256": hashlib.sha256(manifest_bytes).hexdigest()
                if manifest_in_commit
                else None,
            },
            "inputs": inputs,
            "budget": record["budget"],
            "work": record["work"],
            "approval": approval,
            "handoff": {
                key: handoff[key]
                for key in (
                    "id",
                    "from_actor",
                    "to_actor",
                    "from_phase",
                    "to_phase",
                    "revision",
                    "artifact_sha256",
                    "created_at",
                    "accepted_at",
                    "accepted_by",
                )
            },
            "is_fictitious": record["is_fictitious"],
        }
        return ArchitectureProjectDelivery.model_validate(payload).model_dump(
            mode="json"
        )

    def update(self, case_id, **changes):
        record = {**self.get(case_id), **changes}
        self.store.put(f"opening:{case_id}", "opening", record)
        if "status" in changes:
            self.store.event(
                f"opening-step:{case_id}:{changes['status']}",
                case_id,
                "opening.progress",
                {"status": changes["status"]},
            )
        return record

    def deliver(self, record):
        certificate = record["board_approval"]
        self.store.create_handoff(
            f"opening:{record['case_id']}:architecture:board:{certificate['digest']}",
            record["case_id"],
            "meeting-assistant",
            record["architect"],
            "project-opening",
            "architecture",
            revision=1,
            artifact_sha256=certificate["digest"],
        )
        self.store.complete_phase(record["case_id"], "project-opening")
