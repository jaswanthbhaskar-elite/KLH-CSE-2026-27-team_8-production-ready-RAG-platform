"""
The model seam for investigations. The real investigator calls local Ollama; tests install a stub with
set_override(), exactly like llm/runtime.py. Each method returns the model's RAW reply text: validating it is
the job of analysis.py, so the checks run the same way for a real model and for a test stub.
"""

from llm import client, config
from investigations import prompts


def reserve_tokens() -> int:
    """Tokens kept free for the model's JSON reply. Claims with their attributes need more than a short answer."""
    return max(1, min(config.num_ctx() // 2, max(config.generation_tokens(), 1400)))


class OllamaInvestigator:
    def _ask(self, messages: list[dict], schema: dict) -> tuple[str, str]:
        model = client.resolve_model()
        raw, _ = client.chat_json_with_usage(
            model, messages, schema, num_ctx=config.num_ctx(), num_predict=reserve_tokens())
        return raw, model

    def extract(self, question: str, passages: list) -> tuple[str, str]:
        return self._ask(prompts.extract_messages(question, passages), prompts.EXTRACT_SCHEMA)

    def compare(self, question: str, claims: list[dict]) -> tuple[str, str]:
        return self._ask(prompts.compare_messages(question, claims), prompts.COMPARE_SCHEMA)

    def verify(self, question: str, items: list[dict]) -> tuple[str, str]:
        """A second, separate look at whether each quoted sentence supports its claim."""
        return self._ask(prompts.verify_messages(question, items), prompts.VERIFY_SCHEMA)


_override = None
_default = OllamaInvestigator()


def get_investigator():
    return _override if _override is not None else _default


def set_override(investigator) -> None:
    global _override
    _override = investigator
