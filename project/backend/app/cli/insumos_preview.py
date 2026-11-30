"""Generate the five insumos from a transcript file, apart from any case or database.

Uses the same ChatGPT plan session, model, instructions and renderer as the
workflow, so the result is what a real case would produce. Nothing is written to
PostgreSQL. Real inference needs --allow-inference on every run.
"""

import argparse
import hashlib
import json
import time
from contextlib import ExitStack, nullcontext
from pathlib import Path
from uuid import uuid4

from app.core.config import load_environment
from app.integrations.ai.chatgpt_preparer import ChatGPTPreparer
from app.integrations.insumos_export import render_processed_meeting
from app.preparation.processing import ProcessedMeeting
from app.workflow.settings import WorkflowSettings


class MemoryStore:
    """The preparer's bookkeeping, kept in memory for a one-off preview."""

    def __init__(self):
        self.records, self.events = {}, []

    @staticmethod
    def clock():
        return time.time()

    def lock(self, _key):
        return nullcontext()

    def get(self, key):
        return self.records.get(key)

    def put(self, key, _kind, payload):
        self.records[key] = payload

    def event(self, event_id, case_id, kind, payload=None):
        self.events.append({"id": event_id, "kind": kind, "payload": payload})

    def case_events(self, _case_id):
        return self.events


def main():
    load_environment()
    settings = WorkflowSettings.from_environment()
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--transcript", type=Path, required=True)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--model", default=settings.openai_model)
    parser.add_argument(
        "--effort",
        default=settings.preparation_reasoning_effort,
        choices=["low", "medium", "high"],
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--allow-inference", action="store_true")
    mode.add_argument(
        "--package",
        type=Path,
        help="ProcessedMeeting guardado para renderizar sin inferencia.",
    )
    parser.add_argument("--synthetic", action="store_true")
    args = parser.parse_args()
    text = args.transcript.read_bytes().decode("utf-8")
    if not text.strip():
        parser.error("La transcripción está vacía.")

    case_id = f"preview-{uuid4().hex[:8]}"
    store = MemoryStore()
    if args.package:
        package = ProcessedMeeting.model_validate_json(args.package.read_bytes())
    else:
        with ExitStack() as resources:
            preparer = ChatGPTPreparer.from_settings(
                settings,
                store,
                resources,
                allow_inference=True,
                model=args.model,
                effort=args.effort,
            )
            package = preparer(
                {
                    "case_id": case_id,
                    "transcript": text,
                    "input_hash": hashlib.sha256(text.encode()).hexdigest(),
                }
            )

    render_processed_meeting(
        package, case_id, text, args.output, is_synthetic=args.synthetic
    )
    finished = next(
        (
            e["payload"]
            for e in store.events
            if e["kind"] == "preparation.inference_finished"
        ),
        {},
    )
    print(
        json.dumps(
            {
                "output": str(args.output.resolve()),
                "model": finished.get("model"),
                "reasoning_effort": finished.get("reasoning_effort"),
                "near_output_limit": finished.get("near_output_limit"),
                "usage": finished.get("usage"),
            },
            ensure_ascii=False,
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
