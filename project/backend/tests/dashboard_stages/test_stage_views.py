"""Dashboard-facing views of Agents 5 and 6, with in-memory stand-ins."""

import base64
import hashlib
from datetime import date
from types import SimpleNamespace
from uuid import uuid4

from app.delivery.closure import ProjectClosure, _hours
from app.delivery.engineering import EngineeringService


class Store:
    def __init__(self, rows):
        self.rows = rows

    def list(self, kind):
        return [value for row_kind, value in self.rows if row_kind == kind]


def test_engineering_lists_latest_intake_and_its_files():
    code, log = b'resource "aws_s3_bucket" "x" {}', b"apply ok"
    files = {
        hashlib.sha256(raw).hexdigest(): {
            "content_base64": base64.b64encode(raw).decode()
        }
        for raw in (code, log)
    }
    run = {
        "run_id": "12345678-aaaa",
        "evidence": {
            "files": [
                {
                    "role": "implementation",
                    "path": "main.tf",
                    "sha256": hashlib.sha256(code).hexdigest(),
                },
                {
                    "role": "log",
                    "path": "logs/apply.log",
                    "sha256": hashlib.sha256(log).hexdigest(),
                },
            ]
        },
    }
    store = Store(
        [
            (
                "engineering",
                {
                    "case_id": "c1",
                    "operator": "eng",
                    "intake_id": "old",
                    "recorded_at": 1,
                },
            ),
            (
                "engineering",
                {
                    "case_id": "c1",
                    "operator": "eng",
                    "intake_id": "new",
                    "recorded_at": 2,
                },
            ),
            (
                "engineering",
                {
                    "case_id": "c1",
                    "operator": "other",
                    "intake_id": "x",
                    "recorded_at": 3,
                },
            ),
        ]
    )
    repository = SimpleNamespace(
        store=store,
        runs=lambda intake_id: [run],
        file=lambda intake_id, sha: files.get(sha),
    )
    service = EngineeringService(repository, None, "eng")

    assert service.case_intake("c1")["intake_id"] == "new"
    assert service.case_intake("c2") is None
    documents = service.documents("new")
    assert documents["main.tf"] == code
    assert documents["corridas/12345678/apply.log"] == log
    assert "corridas/12345678/evidence.json" in documents


def test_closure_summarizes_report_and_records_presentation():
    decided = []
    row = {
        "delivery_id": uuid4(),
        "status": "completed",
        "error": None,
        "report_timing": None,
        "request": {
            "kind": "case_report",
            "operator": "em",
            "snapshot": {
                "case_id": "c1",
                "technical": None,
                "closure_blockers": [],
                "captured_at": 0,
                "metrics": {
                    "phases": [
                        {
                            "lead_time_seconds": 7200,
                            "process_time_seconds": 3600,
                            "wait_seconds": 1800,
                        },
                        {
                            "lead_time_seconds": None,
                            "process_time_seconds": None,
                            "wait_seconds": None,
                        },
                    ],
                    "rework_cycles": 1,
                },
            },
        },
        "report": {
            "version": 2,
            "status": "approved",
            "artifact": {"artifact_id": "a", "sha256": "0" * 64},
        },
    }
    repository = SimpleNamespace(
        get=lambda report_id: row,
        report_decisions=lambda delivery_id: [],
        artifact=lambda delivery_id, artifact_id: {
            "content": b"%PDF-",
            "filename": "x",
        },
    )
    closure = ProjectClosure(repository, None, "em")
    closure.review = SimpleNamespace(
        operator="em", decide=lambda *args: decided.append(args) or {}
    )

    view = closure.view("c1", "i1")
    assert view["metrics"] == {
        "lead_time": "2.0 h",
        "process_time": "1.0 h",
        "wait_time": "0.5 h",
        "rework": 1,
    }
    assert view["partial"] is False
    assert closure.documents("c1", "i1") == {"informe-v002.pdf": b"%PDF-"}

    closure.present(
        "c1", "i1", date(2026, 11, 30), "Junta directiva", "https://github.com/org/repo"
    )
    decision = decided[0][1]
    assert decision.action == "record_presentation"
    assert decision.presentation.audience == "Junta directiva"
    assert (decision.version, decision.sha256) == (2, "0" * 64)
    assert _hours(None) is None and _hours(3 * 86400) == "3.0 días"
