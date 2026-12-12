from ai_bridge.provider_catalog import persist_discovered_models


def test_persist_discovered_models_deduplicates_and_preserves_metadata():
    calls = []
    synced = []
    provider = {
        'name': 'Demo', 'base_url': 'https://api.example/v1',
        'auth': {'kind': 'api_key'}, 'protocol': 'openai', 'env_key': 'DEMO_KEY',
    }

    result = persist_discovered_models(
        provider,
        [{'id': 'a'}, {'id': 'a'}, ' b ', {}, None],
        add_provider=lambda *args, **kwargs: calls.append((args, kwargs)),
        sync_targets=lambda: synced.append(True),
    )

    assert result == 2
    assert calls[0][0][:4] == ('Demo', 'https://api.example/v1', '', [{'id': 'a'}, ' b '])
    assert calls[0][1] == {
        'auth': {'kind': 'api_key'}, 'protocol': 'openai', 'env_key': 'DEMO_KEY',
    }
    assert synced == [True]


def test_persist_discovered_models_ignores_empty_inputs():
    assert persist_discovered_models({}, [{'id': 'a'}], add_provider=lambda *_a, **_k: None,
                                      sync_targets=lambda: None) == 0
    assert persist_discovered_models({'name': 'Demo'}, [], add_provider=lambda *_a, **_k: None,
                                     sync_targets=lambda: None) == 0
