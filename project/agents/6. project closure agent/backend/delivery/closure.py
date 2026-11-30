"""What the dashboard asks Agent 6: one report per case, its decision and closure.

The report service stays the authority: this module only picks the case's report
identity, asks the existing services to generate or decide, and summarizes them.
"""

from datetime import datetime, time, timezone
from uuid import NAMESPACE_URL, uuid4, uuid5

from app.delivery.models import CaseReportRequest, Presentation, ReportDecision
from app.delivery.report import case_result
from app.delivery.review import ReportReview

REPORT_DELIVERABLES = (
    {"id": "report", "title": "Informe ejecutivo (PDF)", "files": ["informe-*.pdf"]},
    {"id": "sources", "title": "Fuentes y mediciones", "files": ["fuentes-*"]},
)


def _hours(seconds):
    if seconds is None:
        return None
    hours = seconds / 3600
    return f"{hours:.1f} h" if hours < 48 else f"{hours / 24:.1f} días"


class ProjectClosure:
    def __init__(self, repository, case_service, operator):
        self.repository = repository
        self.case_service = case_service
        self.review = ReportReview(repository, operator, case_service)

    @staticmethod
    def report_id(case_id, intake_id):
        return uuid5(NAMESPACE_URL, f"report://{case_id}/{intake_id}")

    def generate(self, case_id, intake_id):
        return self.case_service.generate(
            CaseReportRequest(
                report_id=self.report_id(case_id, intake_id),
                case_id=case_id,
                intake_id=intake_id,
            )
        )

    def _row(self, case_id, intake_id):
        row = self.repository.get(self.report_id(case_id, intake_id))
        if not row or not row["report"]:
            raise LookupError("El informe todavía no existe.")
        return row

    def view(self, case_id, intake_id):
        row = self._row(case_id, intake_id)
        result = case_result(row)
        report = result["report"]
        metrics = result["metrics"]
        phases = [p for p in metrics["phases"] if p["lead_time_seconds"] is not None]
        decisions = self.repository.report_decisions(row["delivery_id"])
        presented = next(
            (
                d["decision"]["presentation"]
                for d in decisions
                if d["decision"]["action"] == "record_presentation"
            ),
            None,
        )
        return {
            "delivery_id": str(row["delivery_id"]),
            "version": report["version"],
            "status": report["status"],
            "partial": bool(result["closure_blockers"]),
            "blockers": result["closure_blockers"],
            "metrics": {
                "lead_time": _hours(sum(p["lead_time_seconds"] for p in phases))
                if phases
                else None,
                "process_time": _hours(
                    sum(p["process_time_seconds"] or 0 for p in phases)
                )
                if phases
                else None,
                "wait_time": _hours(sum(p["wait_seconds"] or 0 for p in phases))
                if phases
                else None,
                "rework": metrics["rework_cycles"],
            },
            "presentation": presented,
        }

    def documents(self, case_id, intake_id):
        row = self._row(case_id, intake_id)
        report = row["report"]
        files = {}
        artifact = report.get("approved_document") or report["artifact"]
        pdf = self.repository.artifact(row["delivery_id"], artifact["artifact_id"])
        if pdf:
            files[f"informe-v{report['version']:03d}.pdf"] = bytes(pdf["content"])
        if report.get("sources"):
            sources = self.repository.artifact(
                row["delivery_id"], report["sources"]["artifact_id"]
            )
            if sources:
                files[f"fuentes-v{report['version']:03d}-{sources['filename']}"] = (
                    bytes(sources["content"])
                )
        return files

    def _decide(self, case_id, intake_id, action, detail, presentation=None):
        row = self._row(case_id, intake_id)
        report = row["report"]
        return self.review.decide(
            row["delivery_id"],
            ReportDecision(
                decision_id=uuid4(),
                version=report["version"],
                sha256=report["artifact"]["sha256"],
                action=action,
                detail=detail,
                presentation=presentation,
            ),
            self.review.operator,
        )

    def decide(self, case_id, intake_id, approve):
        if approve:
            return self._decide(
                case_id,
                intake_id,
                "approve",
                "El Engagement Manager aprobó el informe.",
            )
        return self._decide(
            case_id,
            intake_id,
            "request_changes",
            "El Engagement Manager solicitó ajustes al informe.",
        )

    def present(self, case_id, intake_id, day, audience, reference):
        presented_at = datetime.combine(day, time(12), tzinfo=timezone.utc)
        return self._decide(
            case_id,
            intake_id,
            "record_presentation",
            f"Presentado a {audience}.",
            Presentation(
                presented_at=presented_at, audience=audience, reference=reference
            ),
        )
