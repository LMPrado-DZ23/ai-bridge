"""
Unit tests for ai_bridge/translate.py — Anthropic ↔ OpenAI format translation.
Run with: python -m pytest tests/test_translate.py -v
"""
import json
import os
import sys

import pytest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), '..'))

from ai_bridge import translate
from ai_bridge.translate import (
    to_openai_request,
    to_anthropic_response,
    stream_to_anthropic,
    _sse,
)


# ── to_openai_request ───────────────────────────────────────────────────────

class TestToOpenaiRequest:
    def test_simple_message(self):
        req = {'messages': [{'role': 'user', 'content': 'hello'}]}
        result = to_openai_request(req, 'gpt-4o')
        assert result['model'] == 'gpt-4o'
        assert result['messages'] == [{'role': 'user', 'content': 'hello'}]
        assert result['max_tokens'] == 4096
        assert result['stream'] is False

    def test_system_string(self):
        req = {
            'system': 'You are helpful.',
            'messages': [{'role': 'user', 'content': 'hi'}],
        }
        result = to_openai_request(req, 'm')
        assert result['messages'][0] == {'role': 'system', 'content': 'You are helpful.'}
        assert result['messages'][1]['role'] == 'user'

    def test_system_list(self):
        req = {
            'system': [
                {'type': 'text', 'text': 'Part A.'},
                {'type': 'text', 'text': 'Part B.'},
            ],
            'messages': [{'role': 'user', 'content': 'hi'}],
        }
        result = to_openai_request(req, 'm')
        assert result['messages'][0]['content'] == 'Part A.\nPart B.'

    def test_optional_params_forwarded(self):
        req = {
            'messages': [{'role': 'user', 'content': 'x'}],
            'temperature': 0.7,
            'top_p': 0.9,
            'max_tokens': 100,
            'stream': True,
            'stop_sequences': ['END'],
        }
        result = to_openai_request(req, 'm')
        assert result['temperature'] == 0.7
        assert result['top_p'] == 0.9
        assert result['max_tokens'] == 100
        assert result['stream'] is True
        assert result['stop'] == ['END']

    def test_tool_choice_auto(self):
        req = {
            'messages': [{'role': 'user', 'content': 'x'}],
            'tools': [{'name': 'calc', 'description': '', 'input_schema': {'type': 'object', 'properties': {}}}],
            'tool_choice': {'type': 'auto'},
        }
        result = to_openai_request(req, 'm')
        assert result['tool_choice'] == 'auto'

    def test_tool_choice_any(self):
        req = {
            'messages': [{'role': 'user', 'content': 'x'}],
            'tools': [{'name': 'calc', 'description': '', 'input_schema': {}}],
            'tool_choice': {'type': 'any'},
        }
        result = to_openai_request(req, 'm')
        assert result['tool_choice'] == 'required'

    def test_tool_choice_specific(self):
        req = {
            'messages': [{'role': 'user', 'content': 'x'}],
            'tools': [{'name': 'calc', 'description': '', 'input_schema': {}}],
            'tool_choice': {'type': 'tool', 'name': 'calc'},
        }
        result = to_openai_request(req, 'm')
        assert result['tool_choice'] == {'type': 'function', 'function': {'name': 'calc'}}

    def test_assistant_text_block(self):
        req = {
            'messages': [
                {'role': 'assistant', 'content': [{'type': 'text', 'text': 'Sure!'}]},
                {'role': 'user', 'content': 'ok'},
            ],
        }
        result = to_openai_request(req, 'm')
        assert result['messages'][0] == {'role': 'assistant', 'content': 'Sure!'}

    def test_assistant_tool_use_block(self):
        req = {
            'messages': [
                {
                    'role': 'assistant',
                    'content': [
                        {
                            'type': 'tool_use',
                            'id': 'call_abc',
                            'name': 'my_tool',
                            'input': {'key': 'val'},
                        }
                    ],
                },
            ],
        }
        result = to_openai_request(req, 'm')
        msg = result['messages'][0]
        assert msg['role'] == 'assistant'
        assert len(msg['tool_calls']) == 1
        tc = msg['tool_calls'][0]
        assert tc['id'] == 'call_abc'
        assert tc['function']['name'] == 'my_tool'
        assert json.loads(tc['function']['arguments']) == {'key': 'val'}

    def test_user_tool_result(self):
        req = {
            'messages': [
                {
                    'role': 'user',
                    'content': [
                        {
                            'type': 'tool_result',
                            'tool_use_id': 'call_abc',
                            'content': 'result text',
                        }
                    ],
                },
            ],
        }
        result = to_openai_request(req, 'm')
        msg = result['messages'][0]
        assert msg['role'] == 'tool'
        assert msg['tool_call_id'] == 'call_abc'
        assert msg['content'] == 'result text'

    def test_user_image_base64(self):
        req = {
            'messages': [
                {
                    'role': 'user',
                    'content': [
                        {
                            'type': 'image',
                            'source': {
                                'type': 'base64',
                                'media_type': 'image/png',
                                'data': 'abc123',
                            },
                        }
                    ],
                }
            ],
        }
        result = to_openai_request(req, 'm')
        msg = result['messages'][0]
        assert msg['role'] == 'user'
        parts = msg['content']
        assert parts[0]['type'] == 'image_url'
        assert parts[0]['image_url']['url'] == 'data:image/png;base64,abc123'

    def test_user_mixed_text_and_tool_result(self):
        req = {
            'messages': [
                {
                    'role': 'user',
                    'content': [
                        {'type': 'tool_result', 'tool_use_id': 'c1', 'content': 'done'},
                        {'type': 'text', 'text': 'Thanks!'},
                    ],
                }
            ],
        }
        result = to_openai_request(req, 'm')
        msgs = result['messages']
        # tool result comes first, then user text
        roles = [m['role'] for m in msgs]
        assert 'tool' in roles
        assert 'user' in roles


# ── to_anthropic_response ───────────────────────────────────────────────────

class TestToAnthropicResponse:
    def _make_oai(self, content=None, tool_calls=None, finish='stop', usage=None):
        msg = {'content': content, 'role': 'assistant'}
        if tool_calls:
            msg['tool_calls'] = tool_calls
        return {
            'choices': [{'message': msg, 'finish_reason': finish}],
            'usage': usage or {'prompt_tokens': 10, 'completion_tokens': 5},
        }

    def test_text_response(self):
        oai = self._make_oai(content='Hello')
        result = to_anthropic_response(oai, 'my-model')
        assert result['type'] == 'message'
        assert result['role'] == 'assistant'
        assert result['model'] == 'my-model'
        assert result['content'][0] == {'type': 'text', 'text': 'Hello'}
        assert result['stop_reason'] == 'end_turn'

    def test_stop_reason_mapping(self):
        for oai_reason, expected in [
            ('stop', 'end_turn'),
            ('length', 'max_tokens'),
            ('tool_calls', 'tool_use'),
            ('content_filter', 'stop_sequence'),
        ]:
            oai = self._make_oai(content='x', finish=oai_reason)
            result = to_anthropic_response(oai, 'm')
            assert result['stop_reason'] == expected

    def test_tool_call_response(self):
        tool_calls = [
            {
                'id': 'call_xyz',
                'type': 'function',
                'function': {'name': 'my_fn', 'arguments': '{"a": 1}'},
            }
        ]
        oai = self._make_oai(tool_calls=tool_calls, finish='tool_calls')
        result = to_anthropic_response(oai, 'm')
        block = result['content'][0]
        assert block['type'] == 'tool_use'
        assert block['id'] == 'call_xyz'
        assert block['name'] == 'my_fn'
        assert block['input'] == {'a': 1}

    def test_usage_mapping(self):
        oai = self._make_oai(content='hi', usage={'prompt_tokens': 7, 'completion_tokens': 3})
        result = to_anthropic_response(oai, 'm')
        assert result['usage']['input_tokens'] == 7
        assert result['usage']['output_tokens'] == 3

    def test_invalid_tool_args_fallback(self):
        tool_calls = [
            {
                'id': 'c1',
                'type': 'function',
                'function': {'name': 'fn', 'arguments': 'NOT JSON'},
            }
        ]
        oai = self._make_oai(tool_calls=tool_calls)
        result = to_anthropic_response(oai, 'm')
        # não pode levantar, e não pode esvaziar: o texto quebrado é preservado
        # para o erro aparecer em vez de chamar a ferramenta sem argumento (C20).
        assert result['content'][0]['input'] == {'_unparsed_arguments': 'NOT JSON'}


# ── stream_to_anthropic ─────────────────────────────────────────────────────

def _make_lines(*chunks):
    """Produce SSE lines from dicts."""
    lines = []
    for chunk in chunks:
        lines.append(f'data: {json.dumps(chunk)}')
    lines.append('data: [DONE]')
    return lines


class TestStreamToAnthropic:
    def _collect(self, lines, model='m'):
        return list(stream_to_anthropic(iter(lines), model))

    def _parse_events(self, raw_lines):
        """Parse a list of SSE chunks (each may be multi-line) into (event, data) pairs."""
        result = []
        ev = None
        for item in raw_lines:
            for line in item.split('\n'):
                line = line.strip()
                if line.startswith('event: '):
                    ev = line[7:]
                elif line.startswith('data: ') and ev is not None:
                    try:
                        result.append((ev, json.loads(line[6:])))
                    except json.JSONDecodeError:
                        pass
        return result

    def test_empty_stream_emits_start_and_stop(self):
        lines = ['data: [DONE]']
        events = self._parse_events(self._collect(lines))
        types = [d['type'] for _, d in events]
        assert 'message_start' in types
        assert 'message_stop' in types

    def test_text_stream(self):
        chunk = {
            'choices': [{'delta': {'content': 'Hi!'}, 'finish_reason': None}],
        }
        lines = _make_lines(chunk)
        events = self._parse_events(self._collect(lines))
        types = [d['type'] for _, d in events]
        assert 'message_start' in types
        assert 'content_block_start' in types
        assert 'content_block_delta' in types
        assert 'content_block_stop' in types
        assert 'message_delta' in types
        assert 'message_stop' in types

    def test_text_delta_content(self):
        chunk = {
            'choices': [{'delta': {'content': 'Hello'}, 'finish_reason': None}],
        }
        lines = _make_lines(chunk)
        events = self._parse_events(self._collect(lines))
        deltas = [d for _, d in events if d['type'] == 'content_block_delta']
        assert len(deltas) == 1
        assert deltas[0]['delta']['text'] == 'Hello'

    def test_finish_reason_maps_correctly(self):
        chunk = {'choices': [{'delta': {}, 'finish_reason': 'length'}]}
        lines = _make_lines(chunk)
        events = self._parse_events(self._collect(lines))
        msg_delta = next(d for _, d in events if d['type'] == 'message_delta')
        assert msg_delta['delta']['stop_reason'] == 'max_tokens'

    def test_bytes_lines_decoded(self):
        chunk = {'choices': [{'delta': {'content': 'ok'}, 'finish_reason': None}]}
        raw = f'data: {json.dumps(chunk)}'.encode('utf-8')
        lines = [raw, b'data: [DONE]']
        events = self._parse_events(self._collect(lines))
        deltas = [d for _, d in events if d['type'] == 'content_block_delta']
        assert deltas[0]['delta']['text'] == 'ok'

    def test_tool_call_stream(self):
        chunk1 = {
            'choices': [
                {
                    'delta': {
                        'tool_calls': [
                            {
                                'index': 0,
                                'id': 'call_1',
                                'type': 'function',
                                'function': {'name': 'fn', 'arguments': ''},
                            }
                        ]
                    },
                    'finish_reason': None,
                }
            ]
        }
        chunk2 = {
            'choices': [
                {
                    'delta': {
                        'tool_calls': [
                            {
                                'index': 0,
                                'function': {'arguments': '{"x":1}'},
                            }
                        ]
                    },
                    'finish_reason': 'tool_calls',
                }
            ]
        }
        lines = _make_lines(chunk1, chunk2)
        events = self._parse_events(self._collect(lines))
        types = [d['type'] for _, d in events]
        assert 'content_block_start' in types
        assert 'content_block_delta' in types
        tool_starts = [d for _, d in events if d['type'] == 'content_block_start' and d.get('content_block', {}).get('type') == 'tool_use']
        assert len(tool_starts) == 1
        assert tool_starts[0]['content_block']['name'] == 'fn'


# ── _sse helper ─────────────────────────────────────────────────────────────

def test_sse_format():
    result = _sse('ping', {'type': 'ping'})
    assert result.startswith('event: ping\n')
    assert 'data: ' in result
    assert result.endswith('\n\n')
    data = json.loads(result.split('data: ')[1])
    assert data == {'type': 'ping'}


# ─── conversão de resultado de ferramenta (revisão adversarial) ────────────

def _request_with_tool_result(block):
    return translate.to_openai_request({
        'model': 'x', 'max_tokens': 64,
        'messages': [{'role': 'user', 'content': [block]}],
    }, 'modelo')


def test_tool_error_signal_is_preserved_in_the_text():
    """O wire da OpenAI não tem `is_error`; sem o prefixo o modelo lê falha como sucesso."""
    payload = _request_with_tool_result({
        'type': 'tool_result', 'tool_use_id': 'toolu_1',
        'is_error': True, 'content': 'arquivo não existe',
    })
    message = payload['messages'][-1]
    assert message['role'] == 'tool'
    assert message['tool_call_id'] == 'toolu_1'
    assert message['content'].startswith('Erro:')
    assert 'arquivo não existe' in message['content']


def test_tool_result_without_error_is_untouched():
    payload = _request_with_tool_result({
        'type': 'tool_result', 'tool_use_id': 'toolu_2', 'content': 'ok',
    })
    assert payload['messages'][-1]['content'] == 'ok'


def test_tool_error_with_empty_content_still_signals_failure():
    payload = _request_with_tool_result({
        'type': 'tool_result', 'tool_use_id': 'toolu_3', 'is_error': True, 'content': '',
    })
    assert payload['messages'][-1]['content'].startswith('Erro')


def test_tool_result_image_is_reported_not_silently_dropped():
    payload = _request_with_tool_result({
        'type': 'tool_result', 'tool_use_id': 'toolu_4',
        'content': [{'type': 'text', 'text': 'segue o print'},
                    {'type': 'image', 'source': {'type': 'base64',
                                                 'media_type': 'image/png', 'data': 'AA'}}],
    })
    content = payload['messages'][-1]['content']
    assert 'segue o print' in content
    assert 'omitida' in content


def test_tool_result_without_id_is_skipped_instead_of_raising():
    payload = _request_with_tool_result({
        'type': 'tool_result', 'content': 'sem id',
    })
    assert [m['role'] for m in payload['messages']] == ['user']


# ─── invariantes de tradução (round 18) ─────────────────────────────────
# Não são casos isolados: garantem que nenhum turno desaparece e que nenhuma
# mensagem inválida chega ao provedor.

def _messages(req):
    return translate.to_openai_request(req, 'm')['messages']


@pytest.mark.parametrize('blocks', [
    [{'type': 'thinking', 'thinking': 'pensando'}],
    [{'type': 'redacted_thinking', 'data': 'x'}],
    [{'type': 'server_tool_use', 'id': 'x'}],
])
def test_assistant_turn_never_becomes_an_empty_message(blocks):
    """OpenAI recusa mensagem sem content nem tool_calls: não emitir vazio."""
    msgs = _messages({'messages': [{'role': 'assistant', 'content': blocks}]})
    assert all(m.get('content') or m.get('tool_calls') for m in msgs), msgs


@pytest.mark.parametrize('blocks', [
    [{'type': 'document', 'source': {'type': 'base64', 'data': 'x'}}],
    [{'type': 'unknown_block', 'x': 1}],
])
def test_user_turn_is_never_dropped(blocks):
    """Bloco sem equivalente não pode fazer o turno do usuário sumir."""
    msgs = _messages({'messages': [{'role': 'user', 'content': blocks}]})
    assert msgs, 'turno do usuário desapareceu'
    assert any(m['role'] == 'user' for m in msgs)


def test_tool_ids_are_preserved_end_to_end():
    req = {'messages': [
        {'role': 'assistant', 'content': [
            {'type': 'tool_use', 'id': 'call_abc', 'name': 'soma', 'input': {'a': 1}}]},
        {'role': 'user', 'content': [
            {'type': 'tool_result', 'tool_use_id': 'call_abc', 'content': '2'}]},
    ]}
    msgs = _messages(req)
    call = msgs[0]['tool_calls'][0]
    assert call['id'] == 'call_abc'
    assert msgs[1] == {'role': 'tool', 'tool_call_id': 'call_abc', 'content': '2'}


def test_tool_error_is_flagged_in_text():
    req = {'messages': [{'role': 'user', 'content': [
        {'type': 'tool_result', 'tool_use_id': 'c1', 'content': 'falhou', 'is_error': True}]}]}
    msgs = _messages(req)
    assert msgs[0]['content'].startswith('Erro:')


# ─── invariantes de resposta e stream Anthropic (round 21) ───────────────

def _oai(content='ok', tool_calls=None, finish='stop'):
    message = {'role': 'assistant', 'content': content}
    if tool_calls:
        message['tool_calls'] = tool_calls
    return {'choices': [{'message': message, 'finish_reason': finish}],
            'usage': {'prompt_tokens': 7, 'completion_tokens': 3}}


def test_stop_reason_is_mapped_to_anthropic_vocabulary():
    assert translate.to_anthropic_response(_oai(finish='length'), 'm')['stop_reason'] == 'max_tokens'
    assert translate.to_anthropic_response(_oai(finish='tool_calls'), 'm')['stop_reason'] == 'tool_use'
    assert translate.to_anthropic_response(_oai(finish='stop'), 'm')['stop_reason'] == 'end_turn'


def test_malformed_tool_arguments_are_not_silently_emptied():
    """Argumento quebrado (stream cortado no meio) não pode virar `{}`."""
    broken = [{'id': 'c1', 'type': 'function',
               'function': {'name': 'soma', 'arguments': '{"a": 1'}}]
    result = translate.to_anthropic_response(_oai(None, broken, finish='length'), 'm')
    tool = next(block for block in result['content'] if block['type'] == 'tool_use')
    assert tool['input'], 'argumento inválido virou input vazio'


def _stream(chunks):
    lines = [f'data: {__import__("json").dumps(c)}' for c in chunks] + ['data: [DONE]']
    return list(translate.stream_to_anthropic(iter(lines), 'm'))


def _parse(chunks):
    import json as _json

    events = []
    for raw in chunks:
        head, _, body = raw.partition('\n')
        assert head.startswith('event: '), raw[:40]
        events.append((head[7:], _json.loads(body.split('data: ', 1)[1].strip())))
    return events


def test_stream_starts_and_ends_with_terminal_events():
    events = _parse(_stream([{'choices': [{'delta': {'content': 'oi'}}]}]))
    assert events[0][0] == 'message_start'
    assert events[-1][0] == 'message_stop'


def test_stream_opens_and_closes_every_block():
    events = _parse(_stream([{'choices': [{'delta': {'content': 'oi'}}]}]))
    started = {p['index'] for n, p in events if n == 'content_block_start'}
    stopped = {p['index'] for n, p in events if n == 'content_block_stop'}
    assert started == stopped and started


def test_stream_deltas_reference_an_opened_block():
    events = _parse(_stream([
        {'choices': [{'delta': {'content': 'a'}}]},
        {'choices': [{'delta': {'content': 'b'}}]},
    ]))
    opened = {p['index'] for n, p in events if n == 'content_block_start'}
    for name, payload in events:
        if name == 'content_block_delta':
            assert payload['index'] in opened


def test_stream_reports_the_mapped_stop_reason():
    events = _parse(_stream([{'choices': [{'delta': {'content': 'x'},
                                          'finish_reason': 'length'}]}]))
    delta = next(p for n, p in events if n == 'message_delta')
    assert delta['delta']['stop_reason'] == 'max_tokens'


def test_empty_stream_still_produces_a_terminal_sequence():
    """Upstream sem nenhum chunk não pode devolver corpo vazio: o cliente trava."""
    events = _parse(_stream([]))
    assert events, 'stream vazio não emitiu nada'
    assert events[0][0] == 'message_start'
    assert events[-1][0] == 'message_stop'


def test_premature_eof_is_not_reported_as_end_turn():
    """Stream que acaba sem finish_reason e sem [DONE] foi truncado: não é sucesso."""
    import json as _json

    lines = ['data: ' + _json.dumps({'choices': [{'delta': {'content': 'meia'}}]})]
    events = _parse(list(translate.stream_to_anthropic(iter(lines), 'm')))
    assert any(name == 'error' for name, _payload in events), events
    stop = next(payload for name, payload in events if name == 'message_delta') \
        if any(name == 'message_delta' for name, _ in events) else None
    assert stop is None or stop['delta']['stop_reason'] != 'end_turn'


def test_done_without_finish_reason_is_still_a_normal_end():
    """Alguns provedores mandam [DONE] sem finish_reason: aí terminou de verdade."""
    import json as _json

    lines = ['data: ' + _json.dumps({'choices': [{'delta': {'content': 'ok'}}]}),
             'data: [DONE]']
    events = _parse(list(translate.stream_to_anthropic(iter(lines), 'm')))
    assert not any(name == 'error' for name, _ in events)
    assert events[-1][0] == 'message_stop'


def test_truncated_stream_does_not_end_with_message_stop():
    """Depois do `error`, `message_stop` faria o cliente ler o corte como sucesso.

    Encontrado no teste ponta a ponta (proxy real + upstream HTTP real): o stream
    truncado emitia error e message_stop, nessa ordem.
    """
    lines = ['data: ' + json.dumps({'choices': [{'delta': {'content': 'parcial'}}]})]
    out = ''.join(stream_to_anthropic(iter(lines), 'm'))
    assert 'event: error' in out
    assert 'message_stop' not in out
    assert 'end_turn' not in out


def test_complete_stream_always_ends_with_message_stop():
    """O inverso: stream íntegro fecha com message_stop, e só com ele."""
    lines = [
        'data: ' + json.dumps({'choices': [{'delta': {'content': 'ok'}}]}),
        'data: ' + json.dumps({'choices': [{'delta': {}, 'finish_reason': 'stop'}]}),
        'data: [DONE]',
    ]
    out = ''.join(stream_to_anthropic(iter(lines), 'm'))
    assert 'event: error' not in out
    # 'message_stop' aparece 2x no mesmo frame (evento e type): contar o evento.
    assert out.count('event: message_stop') == 1
    assert out.rstrip().endswith('{"type":"message_stop"}')
