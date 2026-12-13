"""Invariantes de responses_api: nada truncado pode parecer completo."""
import json

import pytest

from ai_bridge import responses_api


def _chat(content=None, tool_calls=None, finish='stop'):
    message = {'role': 'assistant', 'content': content}
    if tool_calls:
        message['tool_calls'] = tool_calls
    return {'choices': [{'message': message, 'finish_reason': finish}],
            'usage': {'prompt_tokens': 10, 'completion_tokens': 5}}


def test_truncated_answer_is_not_reported_as_completed():
    """`finish_reason: length` significa resposta cortada: não é 'completed'."""
    result = responses_api.from_chat_response(_chat('parcial', finish='length'), 'm')
    assert result['status'] == 'incomplete'
    assert result['incomplete_details'], 'detalhe da incompletude ausente'


def test_tool_call_ids_survive_the_round_trip():
    calls = [{'id': 'call_1', 'type': 'function',
              'function': {'name': 'soma', 'arguments': '{"a":1}'}}]
    result = responses_api.from_chat_response(_chat(None, calls), 'm')
    item = next(i for i in result['output'] if i['type'] == 'function_call')
    assert item['call_id'] == 'call_1'
    assert item['name'] == 'soma'
    assert item['arguments'] == '{"a":1}'


def test_output_text_matches_the_message_item():
    result = responses_api.from_chat_response(_chat('olá'), 'm')
    item = next(i for i in result['output'] if i['type'] == 'message')
    assert result['output_text'] == 'olá'
    assert item['content'][0]['text'] == 'olá'


@pytest.mark.parametrize('payload', [{}, {'choices': []}, {'choices': [{}]}])
def test_degenerate_upstream_does_not_crash(payload):
    result = responses_api.from_chat_response(payload, 'm')
    assert isinstance(result['output'], list)
    assert result['object'] == 'response'


def test_usage_is_mapped_to_response_fields():
    result = responses_api.from_chat_response(_chat('x'), 'm')
    assert result['usage']['input_tokens'] == 10
    assert result['usage']['output_tokens'] == 5


def test_function_call_output_stays_attached_to_its_call():
    request = {'input': [
        {'type': 'function_call', 'call_id': 'call_9', 'name': 'soma', 'arguments': '{}'},
        {'type': 'function_call_output', 'call_id': 'call_9', 'output': '2'},
    ]}
    chat = responses_api.to_chat_request(request, 'm')
    roles = [m['role'] for m in chat['messages']]
    assert roles == ['assistant', 'tool']
    assert chat['messages'][1]['tool_call_id'] == 'call_9'
    assert chat['messages'][0]['tool_calls'][0]['id'] == 'call_9'


def test_instructions_become_the_system_message():
    chat = responses_api.to_chat_request({'instructions': 'seja breve',
                                          'input': 'oi'}, 'm')
    assert chat['messages'][0] == {'role': 'system', 'content': 'seja breve'}


# ─── invariantes do stream SSE (round 20) ───────────────────────────────

def _events(chunks):
    events = []
    for chunk in chunks:
        lines = chunk.split("\n")
        assert lines[0].startswith("event: "), chunk[:60]
        assert lines[1].startswith("data: "), chunk[:60]
        events.append((lines[0][7:], json.loads(lines[1][6:])))
    return events


def _response(status="completed", text="ok"):
    return responses_api.from_chat_response(
        {"choices": [{"message": {"content": text}, "finish_reason": "stop"}]}, "m"
    ) | {"status": status}


def test_stream_end_event_matches_the_response_status():
    """Cliente decide pelo NOME do evento: incompleto não pode fechar 'completed'."""
    truncated = _response("incomplete")
    truncated["incomplete_details"] = {"reason": "max_output_tokens"}
    events = _events(responses_api.as_sse(truncated))
    final_name, final_payload = events[-1]
    assert final_name == "response.incomplete"
    assert final_payload["type"] == "response.incomplete"


def test_stream_of_a_complete_answer_ends_with_completed():
    events = _events(responses_api.as_sse(_response()))
    assert events[-1][0] == "response.completed"


def test_every_chunk_is_well_formed():
    for name, payload in _events(responses_api.as_sse(_response())):
        assert payload["type"] == name


def test_created_event_does_not_leak_the_final_text():
    """`response.created` não deve trazer o texto final antes dos deltas."""
    first_name, first_payload = _events(responses_api.as_sse(_response(text="segredo")))[0]
    assert first_name == "response.created"
    assert first_payload["response"]["output"] == []
    assert first_payload["response"]["output_text"] == ""


def test_stream_starts_created_and_ends_with_a_terminal_event():
    events = _events(responses_api.as_sse(_response()))
    assert events[0][0] == "response.created"
    assert events[-1][0] in ("response.completed", "response.incomplete")


def test_content_events_reference_the_added_item():
    events = _events(responses_api.as_sse(_response()))
    added = next(p for n, p in events if n == "response.output_item.added")
    deltas = [p for n, p in events if n == "response.output_text.delta"]
    assert deltas and all(d["item_id"] == added["item"]["id"] for d in deltas)
