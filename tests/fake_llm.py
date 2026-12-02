"""A fake chat model for testing the LangGraph email flow without an API key.

It plays back a script of tool calls per email (found by the subject in the <email> text), the way
the real model would answer. Reply drafts (response_format=json) get a fixed template.
"""
import json
from types import SimpleNamespace


class _ToolCall:
    def __init__(self, n, name, args):
        self.id = f"call_{n}"
        self.type = "function"
        self.function = SimpleNamespace(name=name, arguments=json.dumps(args))

    def model_dump(self):
        return {"id": self.id, "type": "function",
                "function": {"name": self.function.name, "arguments": self.function.arguments}}


def _response(content=None, tool_calls=None):
    return SimpleNamespace(choices=[SimpleNamespace(message=SimpleNamespace(content=content, tool_calls=tool_calls))])


class FakeLLM:
    def __init__(self, scripts: dict, draft_body: str = "Hi,\n\nThanks for your message.\n\nBest regards,\nNoble Nest Inc."):
        self.scripts = {k: list(v) for k, v in scripts.items()}    # subject -> [ [(tool, args), ...], ... ]
        self.draft_body = draft_body
        self.calls = []
        self.chat = SimpleNamespace(completions=SimpleNamespace(create=self.create))
        self._n = 0

    def create(self, model, messages, **kw):
        self.calls.append({"messages": messages, **kw})
        if "response_format" in kw:                                  # Person 1's write_draft()
            return _response(json.dumps({"subject": "Re: your message", "body": self.draft_body}))
        user = next(m["content"] for m in messages if m["role"] == "user")
        subject = next(line[9:] for line in user.splitlines() if line.startswith("Subject: "))
        script = self.scripts.get(subject)
        if not script:
            return _response("I am not sure.")                       # no tool call: the loop must cope
        step = script.pop(0)
        calls = []
        for name, args in step:
            self._n += 1
            calls.append(_ToolCall(self._n, name, args))
        return _response(None, calls)
