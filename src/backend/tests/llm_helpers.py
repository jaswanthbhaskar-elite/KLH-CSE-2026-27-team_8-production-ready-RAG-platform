"""Helpers for the answer-generation tests: a fake Ollama HTTP server and a stub generator."""

import json

import httpx


class FakeOllama:
    """
    An in-process fake of Ollama's HTTP API, plugged in with httpx.MockTransport.
    No network and no model are used. It records every request it receives.
    """

    def __init__(self, models=("llama3.2:3b",), reply=None, status=200, chat_status=200, raise_on=None, usage=None):
        self.models = list(models)
        self.reply = reply
        self.tags_status = status
        self.chat_status = chat_status
        self.usage = usage                # dict, or callable(payload) -> dict, merged into the chat response
        self.raise_on = raise_on          # "tags" | "chat" with an exception in self.exception
        self.exception = None
        self.requests: list[httpx.Request] = []
        self.chat_payloads: list[dict] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.exception and self.raise_on and request.url.path.endswith(self.raise_on):
            raise self.exception
        if request.url.path == "/api/tags":
            return httpx.Response(self.tags_status, json={"models": [{"name": name} for name in self.models]})
        if request.url.path == "/api/chat":
            self.chat_payloads.append(json.loads(request.content))
            if self.chat_status != 200:
                return httpx.Response(self.chat_status, json={"error": "model not found"})
            content = self.reply if isinstance(self.reply, str) else json.dumps(self.reply)
            extra = self.usage(self.chat_payloads[-1]) if callable(self.usage) else (self.usage or {})
            return httpx.Response(200, json={"message": {"role": "assistant", "content": content}, **extra})
        return httpx.Response(404)

    def install(self, monkeypatch):
        import llm.client as ollama_client

        transport = httpx.MockTransport(self.handler)
        real = httpx.Client

        def factory(*args, **kwargs):
            kwargs["transport"] = transport
            return real(*args, **kwargs)

        monkeypatch.setattr(ollama_client.httpx, "Client", factory)
        return self


def reply(answer="Students must arrive 30 minutes early [1].", sufficient=True, citations=(1,)):
    return {"answer": answer, "sufficient": sufficient, "citations": list(citations)}
