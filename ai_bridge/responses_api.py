"""Minimal OpenAI Responses API compatibility layer for Codex clients."""
import json
import uuid
import time


def to_chat_request(data: dict, upstream_model: str, supports_reasoning: bool = False) -> dict:
    messages = []
    instructions = data.get("instructions")
    if instructions:
        messages.append({"role": "system", "content": instructions})

    input_items = data.get("input", "")
    if isinstance(input_items, str):
        if input_items:
            messages.append({"role": "user", "content": input_items})
    elif isinstance(input_items, list):
        # Chat Completions requires one assistant message carrying every
        # tool_call of a turn, followed by the tool messages for all of them.
        # The Responses API lists each call as its own item, so consecutive
        # function_call items are buffered and flushed as a single message.
        pending_calls = []

        def flush_calls():
            if pending_calls:
                messages.append({
                    "role": "assistant",
                    "content": None,
                    "tool_calls": list(pending_calls),
                })
                pending_calls.clear()

        for item in input_items:
            if not isinstance(item, dict):
                continue
            kind = item.get("type", "message")
            if kind == "function_call":
                pending_calls.append({
                    "id": str(item.get("call_id") or item.get("id") or uuid.uuid4().hex),
                    "type": "function",
                    "function": {
                        "name": str(item.get("name", "")),
                        "arguments": str(item.get("arguments", "{}")),
                    },
                })
                continue
            flush_calls()
            if kind == "function_call_output":
                output = item.get("output", "")
                if not isinstance(output, str):
                    output = json.dumps(output, ensure_ascii=False)
                messages.append({
                    "role": "tool",
                    "tool_call_id": str(item.get("call_id", "")),
                    "content": output,
                })
                continue
            # Itens sem conteúdo de conversa (reasoning, item_reference,
            # web_search_call...) não podem virar turno: sem este corte eles
            # caíam no ramo abaixo e injetavam uma mensagem `user` vazia.
            if kind != "message":
                continue
            role = item.get("role", "user")
            # Several OpenAI-compatible upstreams (including DeepSeek) reject
            # the Responses API's "developer" role. Preserve its priority by
            # mapping it to the nearest supported Chat Completions role.
            if role == "developer":
                role = "system"
            content = item.get("content", "")
            if isinstance(content, list):
                pieces = []
                for part in content:
                    if not isinstance(part, dict):
                        continue
                    if part.get("type") in ("input_text", "output_text", "text"):
                        pieces.append(str(part.get("text", "")))
                    elif part.get("type") == "input_image":
                        raise ValueError("O proxy ainda não traduz imagens do formato Responses API.")
                content = "\n".join(pieces)
            if role in ("system", "developer", "user", "assistant"):
                messages.append({"role": role, "content": content})
        flush_calls()

    if not messages:
        messages = [{"role": "user", "content": ""}]

    request = {"model": upstream_model, "messages": messages, "stream": False}
    for source, target in (
        ("temperature", "temperature"),
        ("top_p", "top_p"),
        ("max_output_tokens", "max_tokens"),
        ("tools", "tools"),
        ("tool_choice", "tool_choice"),
        ("parallel_tool_calls", "parallel_tool_calls"),
    ):
        if source in data:
            request[target] = data[source]
    if isinstance(data.get("tools"), list):
        tools = []
        for tool in data["tools"]:
            if not isinstance(tool, dict):
                continue
            if tool.get("type") == "function":
                tools.append({
                    "type": "function",
                    "function": {
                        "name": tool.get("name", ""),
                        "description": tool.get("description", ""),
                        "parameters": tool.get("parameters", {"type": "object", "properties": {}}),
                        **({"strict": tool["strict"]} if "strict" in tool else {}),
                    },
                })
        request["tools"] = tools
    reasoning = data.get("reasoning")
    # Most OpenAI-compatible chat backends reject an effort they do not know
    # (Ollama answers 400 "does not support thinking"), so the field is only
    # forwarded when the provider is explicitly declared reasoning-capable.
    if supports_reasoning and isinstance(reasoning, dict) and reasoning.get("effort"):
        request["reasoning_effort"] = reasoning["effort"]
    return request


def from_chat_response(data: dict, requested_model: str) -> dict:
    choice = (data.get("choices") or [{}])[0]
    message = choice.get("message") or {}
    # `finish_reason` diz se o destino parou por limite. Ignorar isso faz uma
    # resposta cortada parecer completa para o cliente.
    finish_reason = str(choice.get("finish_reason") or "stop")
    truncated = finish_reason in ("length", "max_tokens")
    status = "incomplete" if truncated else "completed"
    incomplete_details = {"reason": "max_output_tokens"} if truncated else None
    output = []
    text = message.get("content")
    if isinstance(text, list):
        text = "".join(str(part.get("text", "")) for part in text if isinstance(part, dict))
    if text:
        output.append({
            "id": "msg_" + uuid.uuid4().hex,
            "type": "message",
            "status": status,
            "role": "assistant",
            "content": [{"type": "output_text", "text": str(text), "annotations": []}],
        })
    for call in (message.get("tool_calls") or []):
        function = call.get("function") or {}
        output.append({
            "id": str(call.get("id") or "fc_" + uuid.uuid4().hex),
            "type": "function_call",
            "status": status,
            "call_id": str(call.get("id") or uuid.uuid4().hex),
            "name": str(function.get("name", "")),
            "arguments": str(function.get("arguments", "{}")),
        })
    usage = data.get("usage") or {}
    return {
        "id": "resp_" + uuid.uuid4().hex,
        "object": "response",
        "created_at": int(time.time()),
        "status": status,
        "error": None,
        "incomplete_details": incomplete_details,
        "model": requested_model,
        "output": output,
        "output_text": str(text or ""),
        "usage": {
            "input_tokens": int(usage.get("prompt_tokens", 0) or 0),
            "output_tokens": int(usage.get("completion_tokens", 0) or 0),
            "total_tokens": int(usage.get("total_tokens", 0) or 0),
        },
    }


def as_sse(response: dict):
    """Emit a Responses-style SSE sequence after the upstream response completes."""
    # `created` anuncia o começo: sem output e sem o texto final, senão o cliente
    # recebe a resposta inteira antes dos deltas e o streaming perde o sentido.
    yield "event: response.created\ndata: " + json.dumps({
        "type": "response.created",
        "response": {**response, "status": "in_progress", "output": [], "output_text": ""},
    }) + "\n\n"
    for output_index, item in enumerate(response.get("output", [])):
        item_id = item.get("id", "item_" + uuid.uuid4().hex)
        if item.get("type") == "message":
            initial = {**item, "status": "in_progress", "content": []}
            yield "event: response.output_item.added\ndata: " + json.dumps({
                "type": "response.output_item.added", "output_index": output_index, "item": initial,
            }) + "\n\n"
            for content_index, part in enumerate(item.get("content", [])):
                yield "event: response.content_part.added\ndata: " + json.dumps({
                    "type": "response.content_part.added", "item_id": item_id,
                    "output_index": output_index, "content_index": content_index,
                    "part": {"type": "output_text", "text": "", "annotations": []},
                }) + "\n\n"
                text = part.get("text", "")
                if text:
                    yield "event: response.output_text.delta\ndata: " + json.dumps({
                        "type": "response.output_text.delta", "item_id": item_id,
                        "output_index": output_index, "content_index": content_index, "delta": text,
                    }) + "\n\n"
                yield "event: response.output_text.done\ndata: " + json.dumps({
                    "type": "response.output_text.done", "item_id": item_id,
                    "output_index": output_index, "content_index": content_index, "text": text,
                }) + "\n\n"
                yield "event: response.content_part.done\ndata: " + json.dumps({
                    "type": "response.content_part.done", "item_id": item_id,
                    "output_index": output_index, "content_index": content_index,
                    "part": part,
                }) + "\n\n"
            yield "event: response.output_item.done\ndata: " + json.dumps({
                "type": "response.output_item.done", "output_index": output_index, "item": item,
            }) + "\n\n"
        else:
            yield "event: response.output_item.added\ndata: " + json.dumps({
                "type": "response.output_item.added", "output_index": output_index,
                "item": {**item, "status": "in_progress"},
            }) + "\n\n"
            yield "event: response.output_item.done\ndata: " + json.dumps({
                "type": "response.output_item.done", "output_index": output_index, "item": item,
            }) + "\n\n"
    # O nome do evento final carrega o veredito: um stream cortado por limite
    # precisa fechar como `response.incomplete`, não como `completed`.
    final = "response.incomplete" if response.get("status") == "incomplete" \
        else "response.completed"
    yield f"event: {final}\ndata: " + json.dumps({
        "type": final, "response": response,
    }) + "\n\n"


def _event(name: str, payload: dict) -> str:
    return f"event: {name}\ndata: {json.dumps(payload, separators=(',', ':'))}\n\n"


def new_response_id() -> str:
    return "resp_" + uuid.uuid4().hex


def stream_failure(requested_model: str, message: str, response_id: str) -> str:
    """Emit the terminal failure for a Responses stream already opened."""
    error = {"type": "server_error", "message": message}
    response = {"id": response_id, "object": "response", "status": "failed",
                "model": requested_model, "output": [], "output_text": "",
                "error": error}
    return _event("error", {"type": "error", "error": error}) + _event(
        "response.failed", {"type": "response.failed", "response": response})


def stream_from_chat(lines, requested_model: str, response_id: str | None = None):
    """Translate Chat Completions SSE incrementally to Responses SSE."""
    response_id = response_id or new_response_id()
    yield _event("response.created", {
        "type": "response.created",
        "response": {"id": response_id, "object": "response",
                      "created_at": int(time.time()), "status": "in_progress",
                      "model": requested_model, "output": [], "output_text": "",
                      "usage": None, "error": None},
    })
    text = []
    tools = {}
    finish_reason = None
    usage = {}
    saw_done = False
    text_id = "msg_" + uuid.uuid4().hex
    text_open = False

    for line in lines:
        if isinstance(line, bytes):
            line = line.decode("utf-8", errors="replace")
        line = line.strip()
        if not line.startswith("data:"):
            continue
        raw = line[5:].strip()
        if raw == "[DONE]":
            saw_done = True
            break
        try:
            chunk = json.loads(raw)
        except json.JSONDecodeError:
            continue
        usage.update(chunk.get("usage") or {})
        choices = chunk.get("choices") or []
        if not choices:
            continue
        choice = choices[0]
        delta = choice.get("delta") or {}
        finish_reason = choice.get("finish_reason") or finish_reason
        part = delta.get("content")
        if part:
            if not text_open:
                text_open = True
                yield _event("response.output_item.added", {
                    "type": "response.output_item.added", "output_index": 0,
                    "item": {"id": text_id, "type": "message", "status": "in_progress",
                              "role": "assistant", "content": []},
                })
                yield _event("response.content_part.added", {
                    "type": "response.content_part.added", "item_id": text_id,
                    "output_index": 0, "content_index": 0,
                    "part": {"type": "output_text", "text": "", "annotations": []},
                })
            text.append(str(part))
            yield _event("response.output_text.delta", {
                "type": "response.output_text.delta", "item_id": text_id,
                "output_index": 0, "content_index": 0, "delta": str(part),
            })
        for call in delta.get("tool_calls") or []:
            index = int(call.get("index", 0))
            fn = call.get("function") or {}
            if index not in tools:
                call_id = str(call.get("id") or "call_" + uuid.uuid4().hex[:12])
                tools[index] = {"id": call_id, "name": str(fn.get("name", "")),
                                "arguments": ""}
                output_index = len(tools) - 1 + int(text_open)
                yield _event("response.output_item.added", {
                    "type": "response.output_item.added", "output_index": output_index,
                    "item": {"id": call_id, "type": "function_call", "status": "in_progress",
                              "call_id": call_id, "name": tools[index]["name"],
                              "arguments": ""},
                })
            args = str(fn.get("arguments", ""))
            if args:
                tools[index]["arguments"] += args
                output_index = len(tools) - 1 + int(text_open)
                yield _event("response.function_call_arguments.delta", {
                    "type": "response.function_call_arguments.delta", "item_id": tools[index]["id"],
                    "output_index": output_index, "delta": args,
                })

    if text_open:
        joined = "".join(text)
        yield _event("response.output_text.done", {
            "type": "response.output_text.done", "item_id": text_id,
            "output_index": 0, "content_index": 0, "text": joined,
        })
        yield _event("response.output_item.done", {
            "type": "response.output_item.done", "output_index": 0,
            "item": {"id": text_id, "type": "message", "status": "completed",
                      "role": "assistant", "content": [{"type": "output_text",
                      "text": joined, "annotations": []}]},
        })
    for offset, call in enumerate(tools.values()):
        output_index = offset + int(text_open)
        yield _event("response.function_call_arguments.done", {
            "type": "response.function_call_arguments.done", "item_id": call["id"],
            "output_index": output_index, "arguments": call["arguments"],
        })
        yield _event("response.output_item.done", {
            "type": "response.output_item.done", "output_index": output_index,
            "item": {"id": call["id"], "type": "function_call", "status": "completed",
                      "call_id": call["id"], "name": call["name"],
                      "arguments": call["arguments"]},
        })

    message = {"role": "assistant", "content": "".join(text) or None}
    if tools:
        message["tool_calls"] = [{"id": c["id"], "type": "function",
                                  "function": {"name": c["name"], "arguments": c["arguments"]}}
                                 for c in tools.values()]
    result = from_chat_response({"choices": [{"message": message,
                                                "finish_reason": finish_reason or "stop"}],
                                 "usage": usage}, requested_model)
    result["id"] = response_id
    if finish_reason is None and not saw_done:
        result["status"] = "incomplete"
        yield _event("response.incomplete", {"type": "response.incomplete", "response": result})
    else:
        yield _event("response.completed", {"type": "response.completed", "response": result})
