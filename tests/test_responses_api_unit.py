"""Invariantes de responses_api: nada truncado pode parecer completo."""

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
