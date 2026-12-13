import json

import pytest

from ai_bridge.goal_state import GoalStore


def test_goal_checkpoint_is_monotonic_and_redacted_metadata_is_rejected(tmp_path):
    store = GoalStore(tmp_path / 'goal.json')
    started = store.start('corrigir continuidade', phase='F1', authorized_files=['ai_bridge/goal_state.py'])
    assert started['checkpoint_seq'] == 0
    checkpoint = store.checkpoint(stage='F1', note='contrato criado', completed_stages=['F0'])
    assert checkpoint['checkpoint_seq'] == 1
    assert store.load()['checkpoint']['stage'] == 'F1'
    with pytest.raises(ValueError, match='obsoleto'):
        store.checkpoint(stage='F1b', expected_seq=0)
    with pytest.raises(ValueError, match='sensível'):
        store.start('token=nao-gravar')


def test_goal_file_is_validated_after_tampering(tmp_path):
    path = tmp_path / 'goal.json'
    store = GoalStore(path)
    store.start('objetivo')
    payload = json.loads(path.read_text(encoding='utf-8'))
    payload['phase'] = 'corrompido'
    path.write_text(json.dumps(payload), encoding='utf-8')
    with pytest.raises(ValueError, match='hash'):
        store.load()
