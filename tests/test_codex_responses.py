"""Regression tests for Codex config safety and Responses API translation."""
import json
try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib

from ai_bridge import codex, config, responses_api

import pytest


def test_codex_connect_and_disconnect_preserve_existing_provider(tmp_path, monkeypatch):
    codex_dir = tmp_path / ".codex"
    codex_dir.mkdir()
    config_file = codex_dir / "config.toml"
    original = '''notify = ["codex-notify", "turn-ended"]

[desktop]
conversationDetailMode = "STEPS_COMMANDS"

[model_providers.invision]
name = "Invision"
base_url = "https://invision.example/v1"
wire_api = "responses"
'''
    config_file.write_text(original, encoding="utf-8")
    monkeypatch.setattr(codex, "CODEX_DIR", codex_dir)
    monkeypatch.setattr(codex, "CODEX_CONFIG", config_file)
    monkeypatch.setattr(codex, "CODEX_CATALOG_FILE", codex_dir / "ai-bridge-models.json")
    monkeypatch.setattr(codex, "_STATE_FILE", codex_dir / ".ai-bridge-state.json")
    monkeypatch.setattr(config, "all_picker_models", lambda: [
        {"value": "DeepSeek/deepseek-chat", "label": "DeepSeek Chat · DeepSeek"}
    ])

    codex.connect(38771)
    connected = config_file.read_text(encoding="utf-8")
    assert 'model_provider = "ai_bridge"' in connected
    assert 'base_url = "http://127.0.0.1:38771/v1"' in connected
    assert '[model_providers.invision]' in connected
    parsed = tomllib.loads(connected)
    assert parsed['model_provider'] == 'ai_bridge'
    assert parsed['model_providers']['ai_bridge']['base_url'] == 'http://127.0.0.1:38771/v1'
    assert parsed['model_providers']['ai_bridge']['model_catalog_url'] == 'http://127.0.0.1:38771/v1/codex-models'
    assert parsed['model_catalog_json'] == (codex_dir / 'ai-bridge-models.json').resolve().as_posix()
    catalog = json.loads((codex_dir / 'ai-bridge-models.json').read_text(encoding='utf-8'))
    assert [model['slug'] for model in catalog['models']] == ['DeepSeek/deepseek-chat']
    assert catalog['models'][0]['displayName'] == 'DeepSeek Chat · DeepSeek'
    assert catalog['models'][0]['display_name'] == 'DeepSeek Chat · DeepSeek'
    assert catalog['models'][0]['provider'] == 'ai_bridge'
    assert catalog['models'][0]['hidden'] is False
    assert catalog['models'][0]['slug'] == 'DeepSeek/deepseek-chat'
    assert '_ai_bridge_port' not in parsed['model_providers']['ai_bridge']
    assert codex._read_port() == 38771
    assert codex.state().connected is True

    codex.disconnect()
    restored = config_file.read_text(encoding="utf-8")
    assert 'model_provider = "ai_bridge"' not in restored
    assert '[model_providers.ai_bridge]' not in restored
    assert '[model_providers.invision]' in restored
    assert 'base_url = "https://invision.example/v1"' in restored
    assert 'conversationDetailMode = "STEPS_COMMANDS"' in restored
    assert codex.state().connected is False
    assert not (codex_dir / 'ai-bridge-models.json').exists()


def test_responses_request_translates_text_and_function_tools():
    request = responses_api.to_chat_request({
        "instructions": "Be concise",
        "input": [
            {"type": "message", "role": "user", "content": [{"type": "input_text", "text": "hello"}]},
            {"type": "function_call_output", "call_id": "call_1", "output": "done"},
        ],
        "tools": [{
            "type": "function", "name": "read_file", "description": "Read a file",
            "parameters": {"type": "object", "properties": {"path": {"type": "string"}}},
        }],
        "max_output_tokens": 128,
    }, "deepseek-chat")

    assert request["model"] == "deepseek-chat"
    assert request["messages"][0] == {"role": "system", "content": "Be concise"}
    assert request["messages"][1] == {"role": "user", "content": "hello"}
    assert request["messages"][2]["role"] == "tool"
    assert request["tools"][0]["function"]["name"] == "read_file"
    assert request["max_tokens"] == 128


def test_responses_result_translates_text_and_tool_calls():
    result = responses_api.from_chat_response({
        "choices": [{
            "message": {
                "content": "hello",
                "tool_calls": [{
                    "id": "call_1", "function": {"name": "read_file", "arguments": '{"path":"a.txt"}'}
                }],
            }
        }],
        "usage": {"prompt_tokens": 5, "completion_tokens": 2, "total_tokens": 7},
    }, "DeepSeek/deepseek-chat")

    assert result["object"] == "response"
    assert result["output"][0]["content"][0]["text"] == "hello"
    assert result["output"][1]["type"] == "function_call"
    assert result["output"][1]["name"] == "read_file"
    assert result["usage"]["total_tokens"] == 7
    events = list(responses_api.as_sse(result))
    assert any("response.output_text.delta" in event for event in events)
    assert any("response.completed" in event for event in events)


def test_responses_stream_translates_incremental_chat_chunks():
    chunks = [
        'data: ' + json.dumps({'choices': [{'delta': {'content': 'hello'},
                                             'finish_reason': None}]}),
        'data: ' + json.dumps({'choices': [{'delta': {'content': ' world'},
                                             'finish_reason': None}]}),
        'data: ' + json.dumps({'choices': [{'delta': {}, 'finish_reason': 'stop'}]}),
        'data: [DONE]',
    ]
    events = list(responses_api.stream_from_chat(chunks, 'Test/model'))
    assert 'response.created' in events[0]
    assert sum('response.output_text.delta' in event for event in events) == 2
    assert 'hello' in ''.join(event for event in events if 'output_text.delta' in event)
    assert 'response.completed' in events[-1]


def test_responses_stream_protocol_failure_has_one_id_and_terminal_error():
    class BrokenStream:
        def __iter__(self):
            yield 'data: ' + json.dumps({'choices': [{'delta': {'content': 'partial'},
                                                        'finish_reason': None}]})
            raise RuntimeError('upstream disconnected')

    response_id = responses_api.new_response_id()
    events = []
    try:
        events.extend(responses_api.stream_from_chat(BrokenStream(), 'Test/model', response_id))
    except RuntimeError:
        events.append(responses_api.stream_failure(
            'Test/model', 'upstream stream interrupted', response_id))
    assert sum('response.created' in event for event in events) == 1
    assert 'response.incomplete' not in events[-1]
    assert 'response.failed' in events[-1]
    assert 'upstream stream interrupted' in responses_api.stream_failure(
        'Test/model', 'upstream stream interrupted', response_id)


def test_escaped_model_list_is_repaired_with_backup(tmp_path, monkeypatch):
    config_file = tmp_path / "config.json"
    config_file.write_text(json.dumps({
        "providers": [{
            "name": "DeepSeek",
            "base_url": "https://api.example/v1",
            "models": [{"id": r"deepseek-chat\ndeepseek-reasoner", "label": r"deepseek-chat\ndeepseek-reasoner"}],
        }],
        "active_model": r"DeepSeek/deepseek-chat\ndeepseek-reasoner",
    }), encoding="utf-8")
    monkeypatch.setattr(config, "CONFIG_FILE", config_file)
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path)
    monkeypatch.setattr(config, "_get_key", lambda _name: "test-key")

    providers = config.get_providers()

    assert [m["id"] for m in providers[0]["models"]] == ["deepseek-chat", "deepseek-reasoner"]
    assert config.get_active_model() == "DeepSeek/deepseek-chat"
    backup = tmp_path / "config.json.ai-bridge-models-backup.json"
    assert backup.exists()
    original = json.loads(backup.read_text(encoding="utf-8"))
    assert len(original["providers"][0]["models"]) == 1


def test_claude_desktop_model_list_uses_compatible_aliases_and_preserves_upstream_ids(monkeypatch):
    monkeypatch.setattr(config, "get_providers", lambda: [{
        "name": "DeepSeek",
        "models": [
            {"id": "deepseek-flash", "label": "DeepSeek Flash"},
            {"id": "deepseek-v4-pro", "label": "DeepSeek V4 Pro"},
        ],
    }])
    monkeypatch.setattr(config, "load", lambda: {"active_model": "DeepSeek/deepseek-flash"})
    models = config.claude_desktop_models()

    assert models == [
        {"name": "claude-sonnet-5", "labelOverride": "DeepSeek Flash · DeepSeek (AI Bridge)"},
        {"name": "claude-sonnet-5-2", "labelOverride": "DeepSeek V4 Pro · DeepSeek (AI Bridge)"},
    ]
    assert config.get_provider_for_model("claude-sonnet-5")["name"] == "DeepSeek"
    assert config.get_model_id("claude-sonnet-5") == "deepseek-flash"
    assert config.get_model_id("claude-sonnet-5-2") == "deepseek-v4-pro"


def test_parallel_function_calls_become_one_assistant_message():
    """Codex emits N function_call items before the N function_call_output items.

    Chat Completions (DeepSeek included) requires every assistant message with
    tool_calls to be followed by the tool messages for *all* its ids, so the
    calls of one turn must share a single assistant message.
    """
    request = responses_api.to_chat_request({
        "input": [
            {"type": "message", "role": "user", "content": [
                {"type": "input_text", "text": "list files"}
            ]},
            {"type": "function_call", "call_id": "call_A", "name": "shell", "arguments": '{"cmd":"dir"}'},
            {"type": "function_call", "call_id": "call_B", "name": "shell", "arguments": '{"cmd":"pwd"}'},
            {"type": "function_call_output", "call_id": "call_A", "output": "a.txt"},
            {"type": "function_call_output", "call_id": "call_B", "output": "C:\\"},
        ],
    }, "deepseek-flash")

    assert [message["role"] for message in request["messages"]] == [
        "user", "assistant", "tool", "tool",
    ]
    assistant = request["messages"][1]
    assert assistant["content"] is None
    assert [call["id"] for call in assistant["tool_calls"]] == ["call_A", "call_B"]
    assert [call["function"]["name"] for call in assistant["tool_calls"]] == ["shell", "shell"]
    assert [message["tool_call_id"] for message in request["messages"][2:]] == ["call_A", "call_B"]


def test_sequential_function_calls_keep_one_assistant_message_each():
    request = responses_api.to_chat_request({
        "input": [
            {"type": "function_call", "call_id": "call_A", "name": "shell", "arguments": "{}"},
            {"type": "function_call_output", "call_id": "call_A", "output": "a"},
            {"type": "function_call", "call_id": "call_B", "name": "shell", "arguments": "{}"},
            {"type": "function_call_output", "call_id": "call_B", "output": "b"},
        ],
    }, "deepseek-flash")

    roles = [message["role"] for message in request["messages"]]
    assert roles == ["assistant", "tool", "assistant", "tool"]
    assert [[call["id"] for call in m["tool_calls"]] for m in request["messages"] if m["role"] == "assistant"] == [
        ["call_A"], ["call_B"],
    ]


def test_function_call_output_accepts_structured_output():
    request = responses_api.to_chat_request({
        "input": [
            {"type": "function_call", "call_id": "call_A", "name": "read", "arguments": "{}"},
            {"type": "function_call_output", "call_id": "call_A", "output": {"ok": True, "lines": 2}},
        ],
    }, "deepseek-flash")

    assert request["messages"][1]["content"] == '{"ok": true, "lines": 2}'


def test_reasoning_effort_is_not_forwarded_by_default():
    """Ollama rejects reasoning_effort on models without thinking support."""
    request = responses_api.to_chat_request({
        "input": "oi",
        "reasoning": {"effort": "high"},
    }, "qwen2.5-coder:7b")

    assert "reasoning_effort" not in request


def test_reasoning_effort_is_forwarded_for_reasoning_capable_provider():
    request = responses_api.to_chat_request({
        "input": "oi",
        "reasoning": {"effort": "high"},
    }, "deepseek-flash", supports_reasoning=True)

    assert request["reasoning_effort"] == "high"


def test_responses_developer_role_is_mapped_to_supported_system_role():
    request = responses_api.to_chat_request({
        "input": [
            {"type": "message", "role": "developer", "content": [
                {"type": "input_text", "text": "Follow the user's instruction."}
            ]},
            {"type": "message", "role": "user", "content": [
                {"type": "input_text", "text": "hello"}
            ]},
        ],
    }, "deepseek-flash")

    assert request["messages"] == [
        {"role": "system", "content": "Follow the user's instruction."},
        {"role": "user", "content": "hello"},
    ]


# ─── itens sem conteúdo de conversa (revisão adversarial) ──────────────────

def test_reasoning_item_does_not_become_an_empty_user_turn():
    """O Codex reenvia itens `reasoning`; eles não são turno de conversa."""
    request = responses_api.to_chat_request({
        'input': [
            {'type': 'reasoning', 'id': 'rs_1', 'summary': []},
            {'type': 'message', 'role': 'user',
             'content': [{'type': 'input_text', 'text': 'olá'}]},
        ],
    }, 'modelo')
    roles = [(m['role'], m['content']) for m in request['messages']]
    assert roles == [('user', 'olá')]


def test_unknown_item_type_is_skipped_not_turned_into_a_message():
    request = responses_api.to_chat_request({
        'input': [
            {'type': 'item_reference', 'id': 'ref_1'},
            {'type': 'message', 'role': 'user',
             'content': [{'type': 'input_text', 'text': 'ok'}]},
        ],
    }, 'modelo')
    assert [m['role'] for m in request['messages']] == ['user']


def test_reasoning_between_call_and_output_keeps_the_pair_together():
    request = responses_api.to_chat_request({
        'input': [
            {'type': 'function_call', 'call_id': 'c1', 'name': 'buscar',
             'arguments': '{"q": "x"}'},
            {'type': 'reasoning', 'id': 'rs_2', 'summary': []},
            {'type': 'function_call_output', 'call_id': 'c1', 'output': 'achado'},
        ],
    }, 'modelo')
    messages = request['messages']
    assert messages[0]['role'] == 'assistant'
    assert messages[0]['tool_calls'][0]['id'] == 'c1'
    assert messages[1] == {'role': 'tool', 'tool_call_id': 'c1', 'content': 'achado'}
    assert len(messages) == 2


def test_image_input_raises_a_clear_error_instead_of_sending_garbage():
    with pytest.raises(ValueError, match='imagens'):
        responses_api.to_chat_request({
            'input': [{'type': 'message', 'role': 'user', 'content': [
                {'type': 'input_image', 'image_url': 'data:...'}]}],
        }, 'modelo')


# ─── state do Codex: atômico e tolerante a corrupção (round 14) ──────────

@pytest.fixture
def codex_home(tmp_path, monkeypatch):
    from ai_bridge import codex

    root = tmp_path / 'codex'
    root.mkdir()
    monkeypatch.setattr(codex, 'CODEX_DIR', root)
    monkeypatch.setattr(codex, 'CODEX_CONFIG', root / 'config.toml')
    monkeypatch.setattr(codex, 'CODEX_CATALOG_FILE', root / 'models.json')
    monkeypatch.setattr(codex, '_STATE_FILE', root / 'state.json')
    return root


def test_corrupt_state_is_treated_as_absent_and_leaves_the_file_alone(codex_home):
    """Sem state legível não dá para provar que o bloco é nosso: não remover."""
    from ai_bridge import codex

    original = 'model = "gpt-5"\n\n[model_providers.ai_bridge]\nbase_url = "http://127.0.0.1:1"\n'
    codex.CODEX_CONFIG.write_text(original, encoding='utf-8')
    codex._STATE_FILE.write_text('{ truncado', encoding='utf-8')

    codex.disconnect()

    assert codex.CODEX_CONFIG.read_text(encoding='utf-8') == original


def test_state_is_written_atomically_without_leftover_temp(codex_home):
    from ai_bridge import codex

    codex._write_state({'backup': None, 'original_model': None})
    assert codex._read_state() == {'backup': None, 'original_model': None}
    assert not (codex_home / 'state.json.tmp').exists()


def test_read_state_rejects_a_non_object(codex_home):
    from ai_bridge import codex

    codex._STATE_FILE.write_text('["lista"]', encoding='utf-8')
    assert codex._read_state() is None
