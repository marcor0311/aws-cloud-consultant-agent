"""Subscription-backed preparation, run only by the durable local worker."""

import hashlib
import json
import logging
from uuid import uuid4

import httpx
from openai import APIError, OpenAI

from app.core.config import private_path
from app.integrations.ai.oauth import RESOURCE, DemoError, checked
from app.integrations.ai.plan_session import PlanSession
from app.integrations.errors import ConfigurationError
from app.preparation.processing import (
    PROCESSOR_INSTRUCTIONS,
    ProcessedMeeting,
    transcript_for_preparation,
)


def generation_key(state):
    identity = [
        state["case_id"],
        state["input_hash"],
        state.get("revision", 0) + 1,
        state.get("feedback", ""),
    ]
    return (
        "preparation-inference:"
        + hashlib.sha256(json.dumps(identity, sort_keys=True).encode()).hexdigest()
    )


class ChatGPTPreparer:
    def __init__(
        self,
        session,
        model,
        store,
        *,
        allow_inference=False,
        max_output_tokens=6000,
        max_attempts=3,
        reasoning_effort="medium",
    ):
        self.session, self.model, self.store = session, model, store
        self.allow_inference = allow_inference
        self.max_output_tokens = max_output_tokens
        self.max_attempts = max_attempts
        self.reasoning_effort = reasoning_effort

    @classmethod
    def from_settings(
        cls, settings, store, resources, *, allow_inference, model=None, effort=None
    ):
        def session_factory():
            client = resources.enter_context(
                httpx.Client(timeout=300, follow_redirects=False)
            )
            return PlanSession(
                client,
                private_path("chatgpt/meeting-assistant"),
                "http://127.0.0.1:8767/auth/callback",
            )

        return cls(
            session_factory,
            model or settings.openai_model,
            store,
            allow_inference=allow_inference,
            max_output_tokens=settings.preparation_max_output_tokens,
            max_attempts=settings.preparation_max_attempts,
            reasoning_effort=effort or settings.preparation_reasoning_effort,
        )

    def _take_grant(self, case_id):
        """A one-time authorization the user gave for this case from the dashboard."""
        key = f"inference-grant:{case_id}"
        grant = self.store.get(key)
        if not grant or grant.get("used"):
            return False
        self.store.put(key, "inference_grant", {**grant, "used": True})
        return True

    def __call__(self, state):
        if not self.allow_inference and not self._take_grant(state["case_id"]):
            raise ConfigurationError("real_inference_requires_explicit_activation")
        if not self.model:
            raise ConfigurationError("configure_workflow_model")
        case_id = state["case_id"]
        key = generation_key(state)
        with self.store.lock(f"preparation-inference:{case_id}"):
            saved = self.store.get(key)
            if saved and saved.get("package"):
                return ProcessedMeeting.model_validate(saved["package"])
            attempts = sum(
                event["kind"] == "preparation.inference_started"
                for event in self.store.case_events(case_id)
            )
            if attempts >= self.max_attempts:
                raise ConfigurationError("chatgpt_preparation_budget_exhausted")
            return self._generate(state, key)

    def _generate(self, state, key):
        try:
            if callable(self.session):
                self.session = self.session()
            headers = self.session.headers()
            catalog = checked(
                self.session.client.get(RESOURCE + "/models", headers=headers),
                "Catálogo del plan",
            ).json()
            models = catalog.get("models", catalog.get("data", []))
            if self.model not in {
                row.get("slug", row.get("id"))
                for row in models
                if row.get("visibility", "list") == "list"
            }:
                raise ConfigurationError("chatgpt_model_unavailable")
        except (DemoError, httpx.HTTPError, ValueError, KeyError):
            raise ConfigurationError("chatgpt_session_requires_attention") from None

        client = OpenAI(
            api_key=self.session.access_token,
            base_url=RESOURCE,
            http_client=self.session.client,
            max_retries=0,
        )
        case_id = state["case_id"]
        attempt_id = uuid4().hex
        receipt = {
            "case_id": case_id,
            "attempt_id": attempt_id,
            "generation_key": key,
            "revision": state.get("revision", 0) + 1,
            "model": self.model,
            "reasoning_effort": self.reasoning_effort,
            "max_output_tokens": self.max_output_tokens,
            "authentication": "chatgpt_plan_oauth",
            "api_key_fallback": False,
        }
        self.store.event(
            f"{attempt_id}:started", case_id, "preparation.inference_started", receipt
        )
        # The dashboard shows this while the model writes the content.
        self.store.put(
            f"generation-progress:{case_id}",
            "generation_progress",
            {"phase": "model", "files": [], "started": self.store.clock()},
        )
        parts, response = {}, None
        status = "failed"
        try:
            with client.responses.create(
                model=self.model,
                store=False,
                stream=True,
                reasoning={"effort": self.reasoning_effort},
                max_output_tokens=self.max_output_tokens,
                instructions=PROCESSOR_INSTRUCTIONS,
                input=[
                    {
                        "role": "user",
                        "content": json.dumps(
                            {
                                "transcript": transcript_for_preparation(
                                    state["transcript"]
                                ),
                                "feedback": state.get("feedback", ""),
                            },
                            ensure_ascii=False,
                        ),
                    }
                ],
                text={
                    "format": {
                        "type": "json_schema",
                        "name": "executive_package",
                        "strict": True,
                        "schema": ProcessedMeeting.generation_schema(),
                    }
                },
            ) as stream:
                for event in stream:
                    index = (
                        getattr(event, "output_index", 0),
                        getattr(event, "content_index", 0),
                    )
                    if event.type == "response.output_text.delta":
                        parts[index] = parts.get(index, "") + event.delta
                    elif event.type == "response.output_text.done":
                        parts[index] = event.text
                    elif event.type in {
                        "response.completed",
                        "response.failed",
                        "response.incomplete",
                    }:
                        response = event.response
                        break
                    elif event.type == "error":
                        raise ConfigurationError("chatgpt_preparation_unavailable")
            if response is None or response.status != "completed":
                status = response.status if response else "incomplete"
                raise ConfigurationError("chatgpt_preparation_incomplete")
            try:
                package = ProcessedMeeting.model_validate_json(
                    "".join(parts[i] for i in sorted(parts))
                )
            except ValueError:
                status = "invalid_output"
                raise ConfigurationError("model_output_or_citations_invalid") from None
            status = "completed"
        except (APIError, httpx.HTTPError):
            raise ConfigurationError("chatgpt_preparation_unavailable") from None
        finally:
            if response and response.incomplete_details:
                receipt["incomplete_reason"] = response.incomplete_details.reason
            receipt.update(
                status=status,
                response_id=response.id if response else None,
                usage=response.usage.model_dump()
                if response and response.usage
                else None,
            )
            usage = receipt["usage"] or {}
            output_tokens = usage.get("output_tokens") or 0
            receipt["near_output_limit"] = (
                output_tokens * 10 >= self.max_output_tokens * 9
            )
            if receipt["near_output_limit"]:
                logging.getLogger(__name__).warning(
                    "Preparación %s cerca del límite: %s/%s tokens de salida (estado %s).",
                    case_id,
                    output_tokens,
                    self.max_output_tokens,
                    status,
                )
            self.store.event(
                f"{attempt_id}:finished",
                case_id,
                "preparation.inference_finished",
                receipt,
            )
        self.store.put(
            key,
            "preparation_inference",
            {**receipt, "package": package.model_dump(mode="json")},
        )
        return package
