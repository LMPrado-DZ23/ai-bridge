"""R6 — diagnóstico do desktop: explica em vez de deixar traceback."""
import sys

from ai_bridge import desktop_probe as dp


def test_probe_reports_reasons_and_actions(monkeypatch):
    monkeypatch.setattr(dp, 'dotnet_runtime', lambda: {'found': False, 'path': ''})
    monkeypatch.setattr(dp, 'pythonnet_state',
                        lambda: {'pythonnet': '3.2.1', 'clr_loader': '0.3.1',
                                 'pywebview': '6.2.1', 'loads': False,
                                 'error': "RuntimeError: Failed to resolve Python.Runtime.Loader.Initialize"})
    monkeypatch.setattr(dp, 'webview2_version', lambda: '120.0.0')

    payload = dp.probe()
    assert payload['native_window_ready'] is False
    assert payload['tested'] is False          # sonda não abre janela
    assert any('pythonnet' in motivo for motivo in payload['reasons'])
    assert any('.NET Desktop Runtime' in acao for acao in payload['actions'])
    assert payload['schema'] == dp.SCHEMA


def test_ready_requires_pythonnet_and_webview2(monkeypatch):
    monkeypatch.setattr(dp, 'dotnet_runtime', lambda: {'found': True, 'path': 'dotnet'})
    monkeypatch.setattr(dp, 'pythonnet_state',
                        lambda: {'pythonnet': '3.2.1', 'clr_loader': '0.3.1',
                                 'pywebview': '6.2.1', 'loads': True, 'error': ''})
    monkeypatch.setattr(dp, 'webview2_version', lambda: '120.0.0')
    assert dp.probe()['native_window_ready'] is True

    monkeypatch.setattr(dp, 'webview2_version', lambda: '')
    payload = dp.probe()
    if sys.platform == 'win32':
        assert payload['native_window_ready'] is False
        assert any('WebView2' in motivo for motivo in payload['reasons'])


def test_pythonnet_state_uses_official_loader(monkeypatch):
    class FakePythonnet:
        def __init__(self):
            self.loaded = False

        def load(self):
            self.loaded = True

    fake = FakePythonnet()
    monkeypatch.setitem(sys.modules, 'pythonnet', fake)
    state = dp.pythonnet_state()
    assert state['loads'] is True
    assert fake.loaded is True


def test_frozen_windows_defaults_pythonnet_to_coreclr(monkeypatch):
    class FakePythonnet:
        def load(self):
            assert os.environ['PYTHONNET_RUNTIME'] == 'coreclr'

    import os

    monkeypatch.setattr(dp.sys, 'frozen', True, raising=False)
    monkeypatch.setattr(dp.sys, 'platform', 'win32')
    monkeypatch.delenv('PYTHONNET_RUNTIME', raising=False)
    monkeypatch.setitem(sys.modules, 'pythonnet', FakePythonnet())
    state = dp.pythonnet_state()
    assert state['loads'] is True


def test_summary_is_actionable(monkeypatch):
    monkeypatch.setattr(dp, 'dotnet_runtime', lambda: {'found': False, 'path': ''})
    monkeypatch.setattr(dp, 'pythonnet_state',
                        lambda: {'pythonnet': '', 'clr_loader': '', 'pywebview': '',
                                 'loads': False, 'error': 'boom'})
    monkeypatch.setattr(dp, 'webview2_version', lambda: '1')
    texto = dp.summary()
    assert 'indisponível' in texto
    assert 'Ação:' in texto
    assert 'Fallback' in texto


def test_ready_summary_does_not_claim_homologation(monkeypatch):
    monkeypatch.setattr(dp, 'probe', lambda: {'native_window_ready': True, 'reasons': [],
                                              'actions': [], 'fallback': 'navegador'})
    texto = dp.summary()
    assert 'não testada' in texto


def test_dotnet_detection_prefers_path(monkeypatch):
    monkeypatch.setattr(dp.shutil, 'which', lambda nome: r'C:\dotnet\dotnet.exe')
    assert dp.dotnet_runtime() == {'found': True, 'path': r'C:\dotnet\dotnet.exe'}
