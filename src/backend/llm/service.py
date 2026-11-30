"""
Answer generation on top of retrieval.

generate_answer(question, hits) returns an Answer or raises an LLMError.
The caller (main.py) decides which API status each outcome becomes.
"""

from dataclasses import dataclass
from typing import Callable

from llm import budget, client, config, prompt
from llm.errors import ContextOverflow, LLMError


@dataclass(frozen=True)
class Answer:
    text: str
    sufficient: bool
    cited_hits: list      # the retrieved passages the model cited, in citation order
    context_hits: list    # every passage that was sent to the model
    model: str
    diagnostics: dict | None = None   # token accounting for the audit log (llm/budget.py)


class OllamaGenerator:
    """The real generator. Tests replace it with a stub (see llm/runtime.py)."""

    def generate(self, question: str, hits: list) -> Answer:
        # 1. Plan the prompt. Raises ContextBudgetExceeded, before any call to Ollama, when the
        #    evidence cannot be fitted safely into the context window.
        plan = budget.plan_context(question, hits)
        diagnostics = plan.diagnostics

        # 2. Ask the model for exactly the window and reply size the plan was made for.
        model = client.resolve_model()
        raw, usage = client.chat_json_with_usage(
            model, plan.messages, prompt.RESPONSE_SCHEMA,
            num_ctx=diagnostics["num_ctx"], num_predict=diagnostics["generation_reserve"],
        )
        diagnostics = {**diagnostics, **self._measured(diagnostics, usage)}

        # 3. If Ollama saw a longer prompt than planned, the estimate was too low and the model may
        #    have lost the start of its instructions. Withhold the answer rather than trust it.
        actual = usage.get("prompt_eval_count")
        if actual is not None and actual > diagnostics["num_ctx"] - diagnostics["generation_reserve"]:
            raise ContextOverflow(diagnostics={**diagnostics, "outcome": "context_overflow"})

        # 4. Citations are numbered over the passages that were really sent, and carry the text that was sent.
        reply = prompt.parse_reply(raw, len(plan.passages))
        return Answer(
            text=reply.answer,
            sufficient=reply.sufficient,
            cited_hits=[plan.passages[number - 1].as_cited_hit() for number in reply.cited],
            context_hits=[p.hit for p in plan.passages],
            model=model,
            diagnostics={**diagnostics, "outcome": "generated"},
        )

    @staticmethod
    def _measured(diagnostics: dict, usage: dict) -> dict:
        """What Ollama reported, and how it compares with the estimate (to tune RAG_TOKEN_SAFETY_FACTOR)."""
        measured = {"ollama_prompt_tokens": usage.get("prompt_eval_count"), "ollama_reply_tokens": usage.get("eval_count")}
        actual, estimated = usage.get("prompt_eval_count"), diagnostics["prompt_tokens_estimated"]
        if actual is not None and estimated:
            measured["actual_over_estimate"] = round(actual / estimated, 3)
        return measured

    def status(self) -> dict:
        """For the admin status page: is Ollama reachable and is the model installed?"""
        try:
            installed = client.list_models()
        except LLMError as error:
            return {"reachable": False, "model": config.configured_model() or None, "model_ready": False,
                    "installed_models": [], "error_code": error.code, "detail": error.reason}
        try:
            return {"reachable": True, "model": client.resolve_model(installed), "model_ready": True,
                    "installed_models": installed, "error_code": None, "detail": None}
        except LLMError as error:
            return {"reachable": True, "model": config.configured_model() or None, "model_ready": False,
                    "installed_models": installed, "error_code": error.code, "detail": error.reason}


GeneratorProvider = Callable[[], OllamaGenerator]
