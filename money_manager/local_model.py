"""A free AI model on this computer, run by Ollama (https://ollama.com). Nothing is sent to the internet.

LocalModel has the same create() call as the Claude client, so the agent loop and its guardrails are
exactly the same for both.
"""

import asyncio
import json
import urllib.error
import urllib.request
from types import SimpleNamespace as Obj

DEFAULT_LOCAL_MODEL = "qwen3:4b-instruct"  # Apache 2.0, 2.5 GB, can call tools
OLLAMA = "http://127.0.0.1:11434/api/chat"
CONTEXT = 8192  # Ollama's own default, 4096, is too small for the instructions and tools
TIMEOUT = 300   # seconds; the first answer also loads the model
# Small models tend to talk about an action instead of doing it, so they get firmer instructions.
RULES = """

How to act:
- Saying that you will do something does nothing. Only a tool call saves, changes or deletes. Call the tool \
in the same reply, and say it is done only after the tool has worked.
- When the user tells you about money they spent or received and gives the amount, call add_transaction at \
once. Choose the category and date yourself. Never ask about the category, the note or a confirmation.
- When several payments are mentioned, call add_transaction once for each.
- To change or delete, call list_transactions, then straight away call update_transaction or \
delete_transactions with the id it returned.
- For a question about a particular payment, call list_transactions with one word from it, such as a name, as the search. Never \
say you cannot find something before you have searched.
- Never change the sign of an amount. If it is negative or zero, save nothing and ask what was meant."""
_direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # never through a proxy


class AgentError(Exception):
    """Something went wrong. The message is safe to show to the user."""


def _to_ollama(system: str, messages: list[dict]) -> list[dict]:
    """The agent's messages in Ollama's format."""
    out, names = [{"role": "system", "content": system}], {}
    for message in messages:
        content = message["content"]
        if isinstance(content, str):
            out.append({"role": message["role"], "content": content})
        elif message["role"] == "assistant":
            calls = [b for b in content if b.type == "tool_use"]
            names |= {b.id: b.name for b in calls}
            entry = {"role": "assistant", "content": "".join(b.text for b in content if b.type == "text")}
            if calls:
                entry["tool_calls"] = [{"function": {"name": b.name, "arguments": b.input}} for b in calls]
            out.append(entry)
        else:
            out += [{"role": "tool", "tool_name": names[b["tool_use_id"]], "content": b["content"]} for b in content]
    return out


def _post(data: dict) -> dict:
    request = urllib.request.Request(OLLAMA, json.dumps(data).encode(), {"Content-Type": "application/json"})
    try:
        with _direct.open(request, timeout=TIMEOUT) as reply:
            return json.load(reply)
    except urllib.error.HTTPError as error:
        if error.code == 404:
            raise AgentError(f"The free AI model is not downloaded yet. Run: ollama pull {data['model']}") from error
        try:
            reason = str(json.load(error)["error"])
        except (ValueError, KeyError, TypeError):
            reason = f"error {error.code}"
        raise AgentError(f"The free AI model could not answer: {reason}") from error
    except TimeoutError as error:
        raise AgentError("The free AI model took too long. Try a shorter question, or a smaller model.") from error
    except (OSError, ValueError) as error:
        raise AgentError("Ollama is not running. Open the Ollama app and try again (see README).") from error


class LocalModel:
    def __init__(self):
        self.beta = Obj(messages=Obj(create=self.create))
        self.calls = 0

    async def create(self, *, model, system, messages, tools, **_) -> Obj:
        if model.endswith("cloud"):
            raise AgentError("Ollama's cloud models send your data to the internet. Choose a model that runs on this computer.")
        reply = await asyncio.to_thread(_post, {
            "model": model, "stream": False, "messages": _to_ollama(system + RULES, messages),
            "tools": [{"type": "function", "function": {
                "name": t["name"], "description": t["description"], "parameters": t["input_schema"]}} for t in tools],
            "options": {"num_ctx": CONTEXT, "num_predict": 1024, "temperature": 0}, "keep_alive": "15m"})
        message, content = reply.get("message") or {}, []
        if message.get("content"):
            content.append(Obj(type="text", text=message["content"]))
        for item in message.get("tool_calls") or []:
            self.calls += 1
            args = item["function"].get("arguments")
            content.append(Obj(type="tool_use", id=f"local-{self.calls}", name=item["function"]["name"],
                               input=args if isinstance(args, dict) else {}))
        if reply.get("done_reason") == "length":
            return Obj(stop_reason="max_tokens", content=content)
        return Obj(stop_reason="tool_use" if message.get("tool_calls") else "end_turn", content=content)
