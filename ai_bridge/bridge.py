"""
pywebview JS bridge — all public methods are callable from the frontend.
"""
import os
import shutil
import subprocess
import sys
import threading
from pathlib import Path
import webbrowser
from urllib.parse import urlparse

import httpx

from . import config as cfg
from . import proxy
from . import claude_code
from . import claude_desktop
from . import codex as codex_mod
from . import launchers
from . import oauth
from . import oauth_login
from . import eventlog
from . import discovery

# Instalação facilitada: o instalador oficial pode demorar (npm/pip).
INSTALL_TIMEOUT_SECONDS = 600.0
AUTOSTART_NAME = 'AI Bridge'
AUTOSTART_KEY = r'Software\Microsoft\Windows\CurrentVersion\Run'


def _autostart_command() -> str:
    import sys
    if getattr(sys, 'frozen', False):
        return f'"{sys.executable}" --tray'
    entry_py = Path(__file__).resolve().parent.parent / 'entry.py'
    return f'"{sys.executable}" "{entry_py}" --tray'


def _autostart_enabled() -> bool:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_KEY) as key:
            value, _ = winreg.QueryValueEx(key, AUTOSTART_NAME)
            return bool(value)
    except (OSError, ImportError):
        return False


def _set_autostart(enabled: bool) -> dict:
    try:
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, AUTOSTART_KEY, 0, winreg.KEY_SET_VALUE) as key:
            if enabled:
                winreg.SetValueEx(key, AUTOSTART_NAME, 0, winreg.REG_SZ, _autostart_command())
            else:
                try:
                    winreg.DeleteValue(key, AUTOSTART_NAME)
                except FileNotFoundError:
                    pass
        return {'ok': True}
    except Exception as exc:
        return {'ok': False, 'error': str(exc)}


_PRESETS = [
    {
        'name': 'DeepSeek',
        'base_url': 'https://api.deepseek.com/v1',
        'models': 'deepseek-chat|DeepSeek Chat\ndeepseek-reasoner|DeepSeek Reasoner',
    },
    {
        'name': 'OpenAI',
        'base_url': 'https://api.openai.com/v1',
        'models': 'gpt-4o|GPT-4o\ngpt-4o-mini|GPT-4o Mini\no1|o1\no3-mini|o3 Mini',
    },
    {
        'name': 'Groq',
        'base_url': 'https://api.groq.com/openai/v1',
        'models': 'llama-3.3-70b-versatile|Llama 3.3 70B\nllama-3.1-8b-instant|Llama 3.1 8B\ngemma2-9b-it|Gemma 2 9B',
    },
    {
        'name': 'Gemini',
        'base_url': 'https://generativelanguage.googleapis.com/v1beta/openai',
        'models': 'gemini-2.0-flash|Gemini 2.0 Flash\ngemini-2.5-pro|Gemini 2.5 Pro\ngemini-2.5-flash|Gemini 2.5 Flash',
    },
    {
        'name': 'Mistral',
        'base_url': 'https://api.mistral.ai/v1',
        'models': 'mistral-large-latest|Mistral Large\nmistral-small-latest|Mistral Small\ncodestral-latest|Codestral',
    },
    {
        'name': 'OpenRouter',
        'base_url': 'https://openrouter.ai/api/v1',
        'models': 'openai/gpt-4o|GPT-4o (OpenRouter)\nanthropic/claude-opus-4-5|Claude Opus 4.5 (OpenRouter)',
    },
    {
        'name': 'Together',
        'base_url': 'https://api.together.xyz/v1',
        'models': 'meta-llama/Llama-3.3-70B-Instruct-Turbo|Llama 3.3 70B Turbo\nQwen/Qwen2.5-Coder-32B-Instruct|Qwen 2.5 Coder 32B',
    },
    {
        'name': 'Ollama',
        'base_url': 'http://localhost:11434/v1',
        'models': 'llama3.2|Llama 3.2\nqwen2.5-coder:7b|Qwen 2.5 Coder 7B\ndeepseek-r1:8b|DeepSeek R1 8B',
    },
    {
        'name': 'Claude Gateway',
        'base_url': 'https://claude-ss.ia.br/v1',
        'models': (
            'claude-sonnet-5|Claude Sonnet 5\n'
            'claude-opus-5-5|Claude Opus 5.5\n'
            'claude-fable-5-1|Claude Fable 5.1\n'
            'claude-haiku-4-5|Claude Haiku 4.5\n'
            'claude-opus-5|Claude Opus 5\n'
            'gpt-6-astra|GPT-6 Astra'
        ),
    },
    # ── Presets OAuth (reaproveitam a sessão da CLI) ──────────────────────────
    {
        'name': 'Codex (OAuth)',
        'base_url': '',
        'auth': {'kind': 'oauth', 'source': 'codex'},
        'protocol': 'responses',
        'models': 'gpt-6-luna|GPT-6 Luna\ngpt-5.6-luna|GPT-5.6 Luna\ngpt-reserve|GPT Reserve',
    },
    {
        'name': 'Claude Code (OAuth)',
        'base_url': '',
        'auth': {'kind': 'oauth', 'source': 'claude'},
        'protocol': 'anthropic',
        'models': 'claude-sonnet-5|Claude Sonnet 5\nclaude-opus-5|Claude Opus 5',
    },
    {
        'name': 'Gemini (OAuth)',
        'base_url': '',
        'auth': {'kind': 'oauth', 'source': 'gemini'},
        'protocol': 'chat',
        'models': 'gemini-2.5-pro|Gemini 2.5 Pro\ngemini-2.5-flash|Gemini 2.5 Flash',
    },
    {
        'name': 'Hugging Face (OAuth)',
        'base_url': '',
        'auth': {'kind': 'oauth', 'source': 'huggingface'},
        'protocol': 'chat',
        'models': 'meta-llama/Llama-3.3-70B-Instruct|Llama 3.3 70B',
    },
]

# Catálogo mostrado no menu "Adicionar provedor".
# kind: "oauth" (assinatura reaproveitada de CLI), "api_key" ou "custom".
# models: strings "id|Label" (mesmo formato do formulário).
CATALOG = [
    # ── Assinaturas via OAuth ────────────────────────────────────────────────
    {
        'id': 'codex', 'label': 'Codex / ChatGPT', 'kind': 'oauth', 'source': 'codex',
        'description': 'Reaproveita a sessão do `codex login` (plano ChatGPT). Protocolo Responses.',
        'base_url': '', 'protocol': 'responses',
        'models': 'gpt-6-luna|GPT-6 Luna\ngpt-5.6-luna|GPT-5.6 Luna\ngpt-reserve|GPT Reserve',
    },
    {
        'id': 'claude', 'label': 'Claude Code', 'kind': 'oauth', 'source': 'claude',
        'description': 'Sessão do Claude Code (Pro/Max). Passthrough Anthropic, preserva tools.',
        'base_url': '', 'protocol': 'anthropic',
        'models': 'claude-sonnet-5|Claude Sonnet 5\nclaude-opus-5|Claude Opus 5',
    },
    {
        'id': 'gemini', 'label': 'Gemini CLI', 'kind': 'oauth', 'source': 'gemini',
        'description': 'Sessão do gemini-cli gravada em ~/.gemini/oauth_creds.json.',
        'base_url': '', 'protocol': 'chat',
        'models': 'gemini-2.5-pro|Gemini 2.5 Pro\ngemini-2.5-flash|Gemini 2.5 Flash',
    },
    {
        'id': 'huggingface', 'label': 'Hugging Face', 'kind': 'oauth', 'source': 'huggingface',
        'description': 'Token do `hf auth login` no router OpenAI-compatible do HF.',
        'base_url': '', 'protocol': 'chat',
        'models': 'meta-llama/Llama-3.3-70B-Instruct|Llama 3.3 70B',
    },
    {
        'id': 'cloudflare', 'label': 'Cloudflare Workers AI', 'kind': 'oauth', 'source': 'cloudflare',
        'description': 'Sessão do `wrangler login`. Informe a URL com accounts/<id>/ai/v1.',
        'base_url': '', 'protocol': 'chat', 'models': '',
    },
    {
        'id': 'copilot', 'label': 'GitHub Copilot', 'kind': 'oauth', 'source': 'copilot',
        'description': 'Token do `gh auth login`. Uso fora do editor é sensível nos termos do GitHub.',
        'base_url': '', 'protocol': 'chat', 'models': '',
    },
    {
        'id': 'gcloud', 'label': 'Google gcloud ADC', 'kind': 'oauth', 'source': 'gcloud',
        'description': '`gcloud auth application-default login`. Informe o endpoint OpenAI-compat do Vertex.',
        'base_url': '', 'protocol': 'chat', 'models': '',
    },
    # ── API key ──────────────────────────────────────────────────────────────
    {
        'id': 'chatgpt-web', 'label': 'ChatGPT Web (codex-chatgpt-web)', 'kind': 'api_key',
        'description': 'Sessão do ChatGPT Web via launcher codex-chatgpt-web em 127.0.0.1:17841 (use a conta logada nele).',
        'base_url': 'http://127.0.0.1:17841/v1', 'protocol': 'responses', 'models': '',
    },
    {
        'id': 'deepseek', 'label': 'DeepSeek', 'kind': 'api_key',
        'description': 'API oficial da DeepSeek (chat completions ou responses).',
        'base_url': 'https://api.deepseek.com/v1', 'protocol': 'chat',
        'models': 'deepseek-chat|DeepSeek Chat\ndeepseek-reasoner|DeepSeek Reasoner',
    },
    {
        'id': 'openai', 'label': 'OpenAI', 'kind': 'api_key',
        'description': 'API da OpenAI com chave (não é a assinatura ChatGPT).',
        'base_url': 'https://api.openai.com/v1', 'protocol': 'chat',
        'models': 'gpt-4o|GPT-4o\ngpt-4o-mini|GPT-4o Mini\no3-mini|o3 Mini',
    },
    {
        'id': 'anthropic', 'label': 'Anthropic (API key)', 'kind': 'api_key',
        'description': 'API Anthropic por chave, no protocolo Messages nativo.',
        'base_url': 'https://api.anthropic.com/v1', 'protocol': 'anthropic',
        'models': 'claude-sonnet-5|Claude Sonnet 5\nclaude-opus-5|Claude Opus 5',
    },
    {
        'id': 'google', 'label': 'Google Gemini (API key)', 'kind': 'api_key',
        'description': 'Endpoint OpenAI-compatible do Google AI Studio.',
        'base_url': 'https://generativelanguage.googleapis.com/v1beta/openai', 'protocol': 'chat',
        'models': 'gemini-2.5-pro|Gemini 2.5 Pro\ngemini-2.5-flash|Gemini 2.5 Flash',
    },
    {
        'id': 'groq', 'label': 'Groq', 'kind': 'api_key',
        'description': 'Inferência rápida (Llama, Qwen e afins).',
        'base_url': 'https://api.groq.com/openai/v1', 'protocol': 'chat',
        'models': 'llama-3.3-70b-versatile|Llama 3.3 70B\nqwen/qwen3.8-27b|Qwen 3.8 27B',
    },
    {
        'id': 'mistral', 'label': 'Mistral', 'kind': 'api_key',
        'description': 'Mistral AI (Large, Small, Codestral).',
        'base_url': 'https://api.mistral.ai/v1', 'protocol': 'chat',
        'models': 'mistral-large-latest|Mistral Large\ncodestral-latest|Codestral',
    },
    {
        'id': 'openrouter', 'label': 'OpenRouter', 'kind': 'api_key',
        'description': 'Um endpoint para centenas de modelos de vários provedores.',
        'base_url': 'https://openrouter.ai/api/v1', 'protocol': 'chat',
        'models': 'openai/gpt-4o|GPT-4o (OpenRouter)\nanthropic/claude-sonnet|Claude Sonnet (OpenRouter)',
    },
    {
        'id': 'together', 'label': 'Together AI', 'kind': 'api_key',
        'description': 'Modelos abertos hospedados (Llama, Qwen…).',
        'base_url': 'https://api.together.xyz/v1', 'protocol': 'chat',
        'models': 'meta-llama/Llama-3.3-70B-Instruct-Turbo|Llama 3.3 70B Turbo',
    },
    {
        'id': 'ollama', 'label': 'Ollama (local)', 'kind': 'api_key',
        'description': 'Modelos locais via http://localhost:11434/v1 (chave pode ser vazia).',
        'base_url': 'http://localhost:11434/v1', 'protocol': 'chat',
        'models': 'qwen3:8b|Qwen3 8B\nllama3.2|Llama 3.2',
    },
    {
        'id': 'ollama-cloud', 'label': 'Ollama Cloud', 'kind': 'api_key', 'env_key': 'OLLAMA_API_KEY',
        'description': 'Modelos hospedados em ollama.com (GLM, Kimi, GPT-OSS…).',
        'base_url': 'https://ollama.com/v1', 'protocol': 'chat',
        'models': 'glm-5.2|GLM 5.2\ndeepseek-v4.1-flash|DeepSeek V4.1 Flash\nkimi-k2.6|Kimi K2.6\ngpt-oss:120b|GPT-OSS 120B',
    },
    {
        'id': 'mimo', 'label': 'Xiaomi MiMo', 'kind': 'api_key', 'env_key': 'MIMO_API_KEY',
        'description': 'API regional da Xiaomi (token-plan-sgp). Chave começa com "tp-".',
        'base_url': 'https://token-plan-sgp.xiaomimimo.com/v1', 'protocol': 'chat',
        'models': 'mimo-v2.6-pro|MiMo v2.6 Pro\nmimo-v2.6-flash|MiMo v2.6 Flash',
    },
    {
        'id': 'moonshot', 'label': 'Moonshot / Kimi', 'kind': 'api_key',
        'description': 'Kimi K2/K3 pela API da Moonshot.',
        'base_url': 'https://api.moonshot.cn/v1', 'protocol': 'chat',
        'models': 'kimi-k2.6|Kimi K2.6\nkimi-k3|Kimi K3',
    },
    {
        'id': 'zhipu', 'label': 'Zhipu GLM', 'kind': 'api_key',
        'description': 'Família GLM da Zhipu AI.',
        'base_url': 'https://open.bigmodel.cn/api/paas/v4', 'protocol': 'chat',
        'models': 'glm-5.2|GLM 5.2\nglm-5.1|GLM 5.1',
    },
    {
        'id': 'xai', 'label': 'xAI Grok', 'kind': 'api_key',
        'description': 'Modelos Grok pela API da xAI.',
        'base_url': 'https://api.x.ai/v1', 'protocol': 'chat',
        'models': 'grok-4.7|Grok 4.7\ngrok-4.6|Grok 4.6',
    },
    {
        'id': 'litellm', 'label': 'LiteLLM (gateway local)', 'kind': 'api_key', 'env_key': 'LITELLM_MASTER_KEY',
        'description': 'Seu gateway LiteLLM em 127.0.0.1:4000 — um endpoint para todos os modelos.',
        'base_url': 'http://127.0.0.1:4000/v1', 'protocol': 'chat',
        'models': 'deepseek-flash|DeepSeek Flash (LiteLLM)\ngpt-5.5|GPT-5.5 (LiteLLM)\nclaude-sonnet-5-5|Claude Sonnet 5.5 (LiteLLM)',
    },
    # ── Qualquer outra IA ────────────────────────────────────────────────────
    {
        'id': 'custom', 'label': 'API personalizada', 'kind': 'custom',
        'description': 'Qualquer endpoint OpenAI/Anthropic-compatible: URL, protocolo, chave e modelos.',
        'base_url': '', 'protocol': 'chat', 'models': '',
    },
]

_TARGETS_META = [
    {
        'id': 'claude_code',
        'name': 'Claude Code',
        'desc': 'Terminal e IDEs',
        'icon': '🤖',
        'protocol': 'anthropic',
    },
    {
        'id': 'claude_desktop',
        'name': 'Claude Desktop',
        'desc': 'App para computador',
        'icon': '🔷',
        'protocol': 'anthropic',
    },
    {
        'id': 'codex',
        'name': 'Codex Desktop',
        'desc': 'App para computador',
        'icon': '⚡',
        'protocol': 'openai',
    },
]



def _agent_installed(agent_id: str) -> bool:
    """Se a CLI daquele agente existe nesta máquina (descoberta, não palpite)."""
    try:
        from . import agent_registry

        payload = agent_registry.discover()
    except Exception:      # noqa: BLE001 - descoberta não pode derrubar a home
        return False
    for item in payload.get('agents') or []:
        if item.get('id') == agent_id:
            return bool(item.get('installed'))
    return False


def _target_state(target_id: str) -> dict:
    if target_id == 'claude_code':
        s = claude_code.state()
        meta = _TARGETS_META[0]
        # Antes era `installed: True` fixo: a tela afirmava instalação que podia não
        # existir. Agora vem da descoberta real da CLI.
        installed = _agent_installed('claude')
        return {**meta, 'installed': installed, 'connected': s.connected, 'port': s.port}
    if target_id == 'claude_desktop':
        s = claude_desktop.state()
        meta = _TARGETS_META[1]
        return {**meta, 'installed': s.installed, 'connected': s.connected, 'port': s.port,
                'mode': s.mode, 'restart_required': s.connected}
    if target_id == 'codex':
        s = codex_mod.state()
        meta = _TARGETS_META[2]
        return {**meta, 'installed': s.installed, 'connected': s.connected, 'port': s.port}
    return {}


def _is_valid_url(url: str) -> bool:
    try:
        p = urlparse(url)
        return p.scheme in ('http', 'https') and bool(p.netloc)
    except Exception:
        return False


# ─── Guarda de URL para abertura no navegador ────────────────────────────────
# `open_url`/`open_external` handed a string to the OS browser. A naive
# ``startswith`` allowlist accepts ``https://github.com/org/repo-evil`` and
# ``javascript:``, so the check compares scheme, host and path boundary.

_EXTERNAL_ALLOWLIST = (
    ('chromewebstore.google.com', '/'),
    ('github.com', '/LMPrado-DZ23/ai-bridge'),
)
_LOCAL_HOSTS = ('127.0.0.1', 'localhost', '::1')


def _host_and_path(url: str) -> tuple[str, str] | None:
    """Return (host, path) for a URL that has no credentials, or None."""
    try:
        parsed = urlparse(str(url or '').strip())
    except ValueError:
        return None
    if parsed.scheme not in ('http', 'https'):
        return None
    if parsed.username or parsed.password:
        return None                      # never open a URL with userinfo
    host = (parsed.hostname or '').lower()
    if not host:
        return None
    return host, parsed.path or '/'


def _path_within(path: str, prefix: str) -> bool:
    """True when ``path`` is ``prefix`` or lives under it as a real segment."""
    if prefix == '/':
        return True
    return path == prefix or path.startswith(prefix.rstrip('/') + '/')


def _is_allowed_browser_url(url: str, *, allow_local: bool) -> bool:
    parsed = _host_and_path(url)
    if parsed is None:
        return False
    host, path = parsed
    if allow_local and host in _LOCAL_HOSTS:
        return True
    scheme = urlparse(str(url).strip()).scheme
    if scheme != 'https':
        return False
    return any(host == allowed_host and _path_within(path, allowed_path)
               for allowed_host, allowed_path in _EXTERNAL_ALLOWLIST)


class Bridge:
    def __init__(self):
        self._lock = threading.Lock()
        self._window = None
        self._tray = None

    def set_window(self, window):
        self._window = window

    def set_tray(self, tray):
        self._tray = tray

    def reconcile_proxy_clients(self) -> dict:
        """Keep managed clients pointed at the proxy port chosen this launch.

        The preferred port may be occupied after a restart, so the proxy can
        legitimately select a fallback.  Persisted client configs must follow
        that actual port or they retain a dead endpoint.
        """
        port = proxy.get_port()
        if not port:
            return {'ok': False, 'updated': [], 'errors': ['proxy parado']}
        updated, errors = [], []
        targets = (
            ('claude_code', lambda: claude_code.state().connected,
             lambda: claude_code.connect(port, cfg.claude_code_models())),
            ('claude_desktop', lambda: claude_desktop.state().mode == 'bridge',
             lambda: claude_desktop.connect(port)),
            ('codex', lambda: codex_mod.state().connected,
             lambda: codex_mod.connect(port)),
        )
        for target_id, is_connected, reconnect in targets:
            try:
                if not is_connected():
                    continue
                current = _target_state(target_id).get('port')
                if current == port:
                    continue
                reconnect()
                updated.append(target_id)
                if target_id in ('claude_desktop', 'codex') and launchers.is_running(target_id):
                    launchers.launch_target(target_id, restart=True)
            except Exception as exc:  # noqa: BLE001 - one client cannot block startup
                errors.append(f'{target_id}: {exc}')
        return {'ok': not errors, 'port': port, 'updated': updated, 'errors': errors}

    # ── Window controls ──────────────────────────────────────────────────────

    def get_logs(self, limit=200):
        """Eventos persistidos (sem prompts/credenciais)."""
        events = eventlog.read_recent(int(limit or 200))
        state = eventlog.status()
        return {'ok': True, 'events': events, 'dir': str(eventlog.log_dir()),
                'count': len(events), 'writable': state.get('writable', True),
                'write_error': state.get('error', '')}

    def get_metrics(self):
        """Contadores do proxy e eventos recentes para a tela de monitoramento."""
        try:
            data = proxy.get_metrics()
        except Exception as exc:
            return {'ok': False, 'error': str(exc)}
        data['port'] = proxy.get_port()
        data['running'] = proxy.is_running()
        return data

    def get_settings(self):
        """Preferências de desktop + estado de autostart e porta do proxy."""
        return {
            'ok': True,
            'settings': cfg.get_settings(),
            'port': proxy.get_port(),
            'autostart': _autostart_enabled(),
        }

    def set_setting(self, key, value):
        """Atualiza uma preferência e aplica efeitos colaterais (autostart)."""
        if key not in cfg.SETTINGS_DEFAULTS:
            return {'ok': False, 'error': 'preferência desconhecida'}
        if key == 'start_with_windows':
            applied = _set_autostart(bool(value))
            if not applied.get('ok'):
                return applied
        settings = cfg.update_settings(**{key: bool(value)})
        return {'ok': True, 'settings': settings, 'autostart': _autostart_enabled()}

    def request_close(self):
        """X da janela: fecha ou esconde conforme a preferência close_to_tray."""
        if cfg.get_settings().get('close_to_tray'):
            self.hide_window()
            return {'ok': True, 'closed': False}
        self.quit()
        return {'ok': True, 'closed': True}

    def minimize(self):
        if self._window:
            self._window.minimize()

    def maximize_window(self):
        """Alterna maximizar/restaurar usando a API nativa do pywebview."""
        if not self._window:
            return {'ok': False, 'error': 'janela indisponível'}
        try:
            if getattr(self, '_maximized', False):
                self._window.restore()
                self._maximized = False
                return {'ok': True, 'state': 'normal'}
            self._window.maximize()
            self._maximized = True
            return {'ok': True, 'state': 'maximized'}
        except Exception as exc:
            return {'ok': False, 'error': str(exc)}

    def get_window_geometry(self):
        """Posição e tamanho atuais da janela (para redimensionar pelas bordas)."""
        if not self._window:
            return {'ok': False, 'error': 'janela indisponível'}
        try:
            return {'ok': True, 'x': int(self._window.x), 'y': int(self._window.y),
                    'width': int(self._window.width), 'height': int(self._window.height)}
        except Exception as exc:
            return {'ok': False, 'error': str(exc)}

    def set_window_geometry(self, x, y, width, height):
        """Move e redimensiona respeitando o tamanho mínimo."""
        if not self._window:
            return {'ok': False, 'error': 'janela indisponível'}
        try:
            w = max(560, int(width))
            h = max(480, int(height))
            self._window.move(int(x), int(y))
            self._window.resize(w, h)
            return {'ok': True, 'x': int(x), 'y': int(y), 'width': w, 'height': h}
        except Exception as exc:
            return {'ok': False, 'error': str(exc)}

    def resize_window(self, width, height):
        """Resize the frameless desktop window within a usable minimum size."""
        if not self._window:
            return {"ok": False, "error": "Janela indisponível."}
        try:
            width = max(520, min(1600, int(width)))
            height = max(500, min(1200, int(height)))
        except (TypeError, ValueError, OverflowError):
            return {"ok": False, "error": "Dimensões inválidas."}
        self._window.resize(width, height)
        return {"ok": True, "width": width, "height": height}

    def close(self):
        """Close the window explicitly; the X button must not leave a hidden process."""
        return self.quit()

    def close_to_tray(self):
        """Explicitly hide the window while keeping the tray icon available."""
        if self._window and self._tray:
            self._window.hide()
            return {"ok": True, "hidden": True}
        if self._window:
            self._window.destroy()
            return {"ok": True, "hidden": False}
        return {"ok": False, "error": "Janela indisponível."}

    def hide_window(self):
        return self.close_to_tray()

    def quit(self):
        """Stop the tray icon and the supervisor, then destroy the window."""
        from . import runtime

        try:
            runtime.shutdown()          # para o supervisor; jobs em voo viram interrupted
        except Exception:               # noqa: BLE001 - fechar o app nunca pode falhar
            pass
        tray, self._tray = self._tray, None
        if tray:
            try:
                tray.stop()
            except Exception:
                pass
        window, self._window = self._window, None
        if window:
            window.destroy()
        return {"ok": True, "closing": True}

    def open_url(self, url: str):
        """Open a vetted URL in the system browser (loopback or approved https)."""
        target = str(url or '').strip()
        if not target or not _is_allowed_browser_url(target, allow_local=True):
            return {'ok': False, 'error': 'URL não permitida'}
        try:
            webbrowser.open(target)
            return {'ok': True}
        except Exception as exc:
            return {'ok': False, 'error': str(exc)}

    # ── State ────────────────────────────────────────────────────────────────

    def state(self) -> dict:
        try:
            providers = cfg.get_providers()
            summaries = [
                {
                    'name': p['name'],
                    'base_url': p['base_url'],
                    'models': [
                        {'id': m['id'], 'label': m.get('label', m['id'])}
                        for m in p.get('models', [])
                    ],
                    'auth': oauth.status(p),
                    'protocol': p.get('protocol', '') or (
                        oauth.get_source(str((p.get('auth') or {}).get('source', 'codex'))).default_protocol
                        if oauth.is_oauth(p) else 'chat'
                    ),
                    'last_test': p.get('last_test') or None,
                }
                for p in providers
            ]

            targets = [_target_state(t['id']) for t in _TARGETS_META]
            picker_models = cfg.all_picker_models()
            active_model = cfg.get_active_model()
            active_model_label = next((m['label'] for m in picker_models if m['value'] == active_model), '')
            any_connected = any(t['connected'] for t in targets)
            connected_port = next((t['port'] for t in targets if t['connected']), proxy.get_port())

            return {
                'ok': True,
                'providers': summaries,
                'targets': targets,
                'models': picker_models,
                'active_model': active_model,
                'active_model_label': active_model_label,
                'model_count': len(picker_models),
                # legacy fields for any callers that still check them
                'connected': any_connected,
                'port': connected_port,
                'configured_port': cfg.get_port(),
                # Porta pedida ocupada: o app subiu em outra e o cliente apontado
                # para a porta original deixaria de funcionar em silêncio.
                'port_fallback': bool(proxy.get_port() and proxy.get_port() != cfg.get_port()),
                'proxy_running': proxy.is_running(),
            }
        except Exception as e:
            return {'ok': False, 'error': str(e)}

    # ── Provider management ──────────────────────────────────────────────────

    def get_provider_detail(self, name: str) -> dict:
        """Return provider data for editing — API key is never returned."""
        try:
            for p in cfg.get_providers():
                if p['name'] == name:
                    models_raw = '\n'.join(
                        f"{m['id']}|{m['label']}" if m.get('label') and m['label'] != m['id'] else m['id']
                        for m in p.get('models', [])
                    )
                    stored_key = cfg.get_api_key(name)
                    return {
                        'ok': True,
                        'name': p['name'],
                        'base_url': p['base_url'],
                        'models_raw': models_raw,
                        'has_key': bool(stored_key),
                        'has_cookie': bool(cfg.get_cookie(name)),
                        'env_key': p.get('env_key', ''),
                        'auth': p.get('auth') or {'kind': 'api_key'},
                        'auth_status': oauth.status(p),
                        'protocol': p.get('protocol', ''),
                        # api_key is intentionally NEVER returned to the frontend
                    }
            return {'ok': False, 'error': f'Provedor "{name}" não encontrado'}
        except Exception as e:
            return {'ok': False, 'error': str(e)}

    def add_provider(self, name: str, base_url: str, api_key: str, models_raw: str,
                     auth: dict = None, protocol: str = '', env_key: str = '',
                     cookie: str = '') -> dict:
        with self._lock:
            try:
                name = name.strip()
                base_url = (base_url or '').strip().rstrip('/')
                api_key = (api_key or '').strip()
                auth_kind = str((auth or {}).get('kind', '')).lower()
                is_oauth = auth_kind == 'oauth'
                is_cookie = auth_kind == 'cookie'

                if not name:
                    return {'ok': False, 'error': 'Nome do provedor é obrigatório'}
                if is_cookie:
                    if not base_url:
                        return {'ok': False, 'error': 'Informe a URL base do endpoint que aceita o cookie.'}
                    if not _is_valid_url(base_url):
                        return {'ok': False, 'error': 'URL inválida. Use o formato https://api.example.com/v1'}
                    cookie = (cookie or '').strip()
                    existing = next((p for p in cfg.get_providers() if p['name'] == name), None)
                    if not cookie and not (existing and cfg.get_cookie(name)):
                        return {'ok': False, 'error': 'Cole o cookie de sessão (ou mantenha o existente).'}
                elif is_oauth:
                    # OAuth: a URL é opcional (a fonte define o padrão) e não há chave.
                    if base_url and not _is_valid_url(base_url):
                        return {'ok': False, 'error': 'URL inválida. Use o formato https://api.example.com/v1'}
                    source = str(auth.get('source', '') or '')
                    try:
                        source_obj = oauth.get_source(source)
                    except ValueError as exc:
                        return {'ok': False, 'error': str(exc)}
                    if not base_url and not source_obj.default_base_url:
                        return {'ok': False,
                                'error': f'{source_obj.label}: informe a base_url do provedor.'}
                else:
                    if not base_url:
                        return {'ok': False, 'error': 'URL base é obrigatória'}
                    if not _is_valid_url(base_url):
                        return {'ok': False, 'error': 'URL inválida. Use o formato https://api.example.com/v1'}

                    env_key = (env_key or '').strip()

                    # When editing, a blank key means "keep the existing key"
                    if not api_key and not env_key:
                        existing = next((p for p in cfg.get_providers() if p['name'] == name), None)
                        if existing:
                            api_key = existing.get('api_key', '')
                    if not api_key and not env_key:
                        return {'ok': False, 'error': 'Chave de API é obrigatória (ou informe a variável de ambiente).'}

                models = []
                for line in models_raw.strip().splitlines():
                    line = line.strip()
                    if not line:
                        continue
                    if '|' in line:
                        mid, label = line.split('|', 1)
                        models.append({'id': mid.strip(), 'label': label.strip()})
                    else:
                        models.append({'id': line, 'label': line})

                if not models:
                    return {'ok': False, 'error': 'Adicione pelo menos um modelo'}

                cfg.add_provider(name, base_url, api_key, models,
                                 auth=auth if (is_oauth or is_cookie) else None,
                                 protocol=protocol or None,
                                 env_key=(env_key or '').strip() or None,
                                 cookie=cookie if is_cookie else None)
                self._sync_connected_targets()
                restart_required_targets = []
                if claude_code.is_connected():
                    restart_required_targets.append('Claude Code')
                if claude_desktop.is_connected():
                    restart_required_targets.append('Claude Desktop')
                if codex_mod.is_connected():
                    restart_required_targets.append('Codex Desktop')
                return {'ok': True, 'restart_required_targets': restart_required_targets}
            except Exception as e:
                return {'ok': False, 'error': str(e)}

    def set_active_model(self, value: str) -> dict:
        try:
            cfg.set_active_model(value)
            self._sync_connected_targets()
            return {'ok': True, 'active_model': cfg.get_active_model()}
        except Exception as e:
            return {'ok': False, 'error': str(e)}

    def remove_provider(self, name: str) -> dict:
        with self._lock:
            try:
                cfg.remove_provider(name)
                models = cfg.all_picker_models()
                if models:
                    self._sync_connected_targets()
                else:
                    # No providers left — disconnect everything
                    self._disconnect_all()
                return {'ok': True}
            except Exception as e:
                return {'ok': False, 'error': str(e)}

    def _sync_connected_targets(self):
        """Push updated model list to all currently-connected targets."""
        if not proxy.is_running():
            return
        port = proxy.get_port()
        models = cfg.all_picker_models()
        if claude_code.is_connected():
            claude_code.connect(port, models)
        if claude_desktop.is_connected():
            claude_desktop.connect(port)
        if codex_mod.is_connected():
            codex_mod.update_models()

    def _disconnect_all(self):
        if claude_code.is_connected():
            claude_code.disconnect()
        if claude_desktop.is_connected():
            claude_desktop.disconnect()
        if codex_mod.is_connected():
            codex_mod.disconnect()

    def _persist_discovered_models(self, provider: dict, models: list,
                                   resolved_base_url: str = '') -> int:
        """Replace a provider's stale preset list with a successful catalog.

        A successful discovery is the authoritative model list for that
        endpoint.  Persisting it keeps the provider card and Claude/Codex
        catalogs from advertising retired aliases or duplicate presets while
        preserving the existing auth, protocol and environment-key metadata.
        """
        if not provider or not models:
            return 0
        unique_models = []
        seen_ids = set()
        for model in models:
            model_id = model if isinstance(model, str) else (model or {}).get('id')
            model_id = str(model_id or '').strip()
            if model_id and model_id not in seen_ids:
                seen_ids.add(model_id)
                unique_models.append(model)
        if not unique_models:
            return 0
        cfg.add_provider(
            provider['name'],
            provider.get('base_url') or resolved_base_url,
            '',
            unique_models,
            auth=provider.get('auth'),
            protocol=provider.get('protocol'),
            env_key=provider.get('env_key'),
        )
        self._sync_connected_targets()
        return len(unique_models)

    def test_provider(self, base_url: str, api_key: str, provider_name: str = None) -> dict:
        """Test connectivity. If api_key is blank and provider_name is given, uses the stored key.

        OAuth providers are validated by resolving the stored CLI session (and
        refreshing it when expired) instead of probing ``/models``, which most
        OAuth-backed endpoints do not expose.
        """
        if provider_name:
            provider = cfg.get_provider(provider_name)
            if provider and str((provider.get('auth') or {}).get('kind', '')).lower() == 'cookie':
                if not cfg.get_cookie(provider_name):
                    return {'ok': False, 'error': 'Cookie de sessão ausente para este provedor.', 'auth_required': True}
                try:
                    resolved = oauth.resolve(provider)
                except Exception as exc:  # noqa: BLE001 - surfaced in the UI
                    return {'ok': False, 'error': str(exc)}
                base = resolved.base_url.rstrip('/')
                try:
                    probe = httpx.get(f'{base}/models', headers=resolved.headers, timeout=15.0,
                                      follow_redirects=False)
                    if probe.status_code < 400:
                        try:
                            count = len((probe.json() or {}).get('data') or [])
                        except ValueError:
                            count = 0
                        return {'ok': True, 'cookie': True, 'models': count,
                                'message': f'Cookie aceito — {count} modelo(s) em /models.'}
                except Exception as exc:  # noqa: BLE001 - reported to the user
                    return {'ok': False, 'error': f'Falha ao contatar {base}: {exc}'}
                model_id = ((provider.get('models') or [{}])[0]).get('id', '')
                if not model_id:
                    return {'ok': False, 'error': f'HTTP {probe.status_code} em /models e nenhum modelo configurado para testar inferência.'}
                try:
                    reply = httpx.post(f'{base}/chat/completions', headers=resolved.headers,
                                       json={'model': model_id, 'max_tokens': 1,
                                             'messages': [{'role': 'user', 'content': 'ping'}]},
                                       timeout=20.0, follow_redirects=False)
                except Exception as exc:  # noqa: BLE001
                    return {'ok': False, 'error': f'Falha na inferência: {exc}'}
                if reply.status_code < 400:
                    return {'ok': True, 'cookie': True,
                            'message': 'Cookie aceito — inferência respondeu.'}
                return {'ok': False, 'error': f'Cookie recusado pelo endpoint (HTTP {reply.status_code}).'}
            if provider and oauth.is_oauth(provider):
                try:
                    resolved = oauth.resolve(provider, force_refresh=True)
                except oauth.MissingCredentials as exc:
                    return {'ok': False, 'error': str(exc), 'auth_required': True}
                except Exception as exc:  # noqa: BLE001 - surfaced in the UI
                    return {'ok': False, 'error': str(exc)}
                result = {
                    'ok': True,
                    'oauth': True,
                    'verification': 'oauth_session',
                    'source': resolved.source,
                    'protocol': resolved.protocol,
                    'base_url': resolved.base_url,
                    'account_id': resolved.account_id,
                    'message': 'Sessão OAuth válida (token renovado se necessário).',
                }
                # Alguns backends OAuth (Anthropic, por exemplo) expõem um
                # catálogo oficial. Outros, como o backend do Codex, não.
                # Descoberta é oportunista e nunca transforma ausência de
                # /models em falha de autenticação.
                if str((provider.get('auth') or {}).get('source', '')).lower() != 'codex':
                    try:
                        found = discovery.fetch_models(
                            resolved.base_url, resolved.headers, provider_name,
                        )
                    except Exception:  # noqa: BLE001 - OAuth já foi validado
                        found = {'ok': False}
                    if found.get('ok'):
                        ids = [m.get('id') for m in found.get('models', []) if m.get('id')]
                        saved = self._persist_discovered_models(
                            provider, found.get('models', []), resolved.base_url,
                        )
                        result['models'] = ids
                        result['models_count'] = len(ids)
                        result['models_saved'] = saved
                        result['message'] = (
                            f"Sessão OAuth válida — {len(ids)} modelo(s) descoberto(s)."
                        )
                    else:
                        result['discovery'] = 'unavailable'
                return result

        # The providers screen intentionally calls this action with only the
        # provider name.  Rehydrate the saved endpoint as well as the saved
        # credential; otherwise the request becomes ``/models`` and the UI
        # reports a misleading connection failure for stored API providers.
        if provider_name:
            provider = cfg.get_provider(provider_name) or {}
            if not base_url:
                base_url = provider.get('base_url') or ''

        if not api_key and provider_name:
            api_key = cfg.get_api_key(provider_name) or ''
            if not api_key:
                provider_row = cfg.get_provider(provider_name) or {}
                env_name = str(provider_row.get('env_key') or '').strip()
                if env_name:
                    api_key = os.environ.get(env_name, '') or ''
        if not api_key:
            return {'ok': False, 'error': 'Chave API não informada.'}
        try:
            url = base_url.rstrip('/') + '/models'
            resp = httpx.get(
                url,
                headers={'Authorization': f'Bearer {api_key}', 'User-Agent': 'ai-bridge/1.0.0'},
                timeout=10.0,
            )
            if resp.status_code == 200:
                data = resp.json()
                ids = [m.get('id', '') for m in data.get('data', [])]
                models = [m for m in data.get('data', []) if isinstance(m, dict) and m.get('id')]
                saved = 0
                if provider_name:
                    provider = cfg.get_provider(provider_name)
                    if provider:
                        saved = self._persist_discovered_models(provider, models, base_url)
                return {'ok': True, 'models': ids[:30], 'models_count': len(ids),
                        'models_saved': saved}

            # Surface a useful provider diagnostic without ever echoing the
            # submitted API key back into the UI.
            detail = ''
            try:
                payload = resp.json()
                error = payload.get('error', payload) if isinstance(payload, dict) else payload
                if isinstance(error, dict):
                    detail = str(error.get('message') or error.get('detail') or error.get('code') or '')
                elif isinstance(error, str):
                    detail = error
            except Exception:
                detail = (getattr(resp, 'text', '') or '').strip()
            if api_key:
                detail = detail.replace(api_key, '[chave ocultada]')
            detail = detail[:220].strip()

            if resp.status_code == 401:
                message = 'HTTP 401 — autenticação recusada. Confira a chave API e se ela pertence a este provedor.'
            elif resp.status_code == 403:
                message = 'HTTP 403 — acesso negado pelo provedor. Confira permissões, conta e saldo.'
            elif resp.status_code == 404:
                message = 'HTTP 404 — endpoint não encontrado. Confira a URL base do provedor.'
            else:
                message = f'HTTP {resp.status_code} — o provedor recusou a solicitação.'
            if detail:
                message += f' Detalhe: {detail}'
            return {'ok': False, 'error': message, 'status_code': resp.status_code}
        except httpx.ConnectError:
            return {'ok': False, 'error': 'Não foi possível conectar. Verifique a URL.'}
        except httpx.TimeoutException:
            return {'ok': False, 'error': 'Timeout ao conectar.'}
        except Exception as e:
            return {'ok': False, 'error': str(e)}

    # ── OAuth ────────────────────────────────────────────────────────────────

    def oauth_status(self, name: str) -> dict:
        """Report whether an OAuth provider has a usable session (never the token)."""
        provider = cfg.get_provider(name)
        if not provider:
            return {'ok': False, 'error': f'Provedor "{name}" não encontrado'}
        return {'ok': True, 'auth': oauth.status(provider)}

    def reauth_oauth(self, name: str) -> dict:
        """Renew the session now; if the refresh fails, start a fresh login."""
        provider = cfg.get_provider(name)
        if not provider or not oauth.is_oauth(provider):
            return {'ok': False, 'error': 'Provedor OAuth não encontrado'}
        try:
            auth = oauth.resolve(provider, force_refresh=True)
        except oauth.MissingCredentials:
            fallback = self.get_oauth_login_url(name)
            if fallback.get('ok'):
                fallback['message'] = 'Sessão expirada — login aberto no navegador.'
            return fallback
        except Exception as exc:  # noqa: BLE001 - surfaced in the UI
            return {'ok': False, 'error': str(exc)}
        return {
            'ok': True,
            'renewed': True,
            'source': auth.source,
            'protocol': auth.protocol,
            'account_id': auth.account_id,
            'message': 'Sessão renovada.',
        }

    def open_external(self, url: str) -> dict:
        """Abre no navegador do sistema apenas URLs aprovadas (sem navegar no webview)."""
        target = str(url or '').strip()
        if not _is_allowed_browser_url(target, allow_local=False):
            return {'ok': False, 'error': 'URL não permitida'}
        try:
            webbrowser.open(target)
            return {'ok': True}
        except Exception as exc:
            return {'ok': False, 'error': str(exc)}

    def get_oauth_login_url(self, name: str) -> dict:
        """Start the bridge's own PKCE login and open the browser."""
        provider = cfg.get_provider(name)
        if not provider or not oauth.is_oauth(provider):
            return {'ok': False, 'error': 'Provedor OAuth não encontrado'}
        try:
            begun = oauth_login.begin(provider)
        except ValueError as exc:
            return {'ok': False, 'error': str(exc)}
        webbrowser.open(begun['url'])
        return {
            'ok': True,
            'url': begun['url'],
            'state': begun['state'],
            'source': begun['source'],
            'redirect_uri': begun.get('redirect_uri', ''),
            'hint': 'Conclua o login no navegador; o AI Bridge recebe o código no callback local.',
        }

    # ── Multi-target connect ─────────────────────────────────────────────────

    def connect_target(self, target_id: str) -> dict:
        with self._lock:
            try:
                if not cfg.get_providers():
                    return {'ok': False, 'error': 'Adicione pelo menos um provedor antes de conectar'}

                port = proxy.start()

                if target_id == 'claude_code':
                    claude_code.connect(port, cfg.claude_code_models())
                elif target_id == 'claude_desktop':
                    claude_desktop.connect(port)
                elif target_id == 'codex':
                    codex_mod.connect(port)
                else:
                    return {'ok': False, 'error': f'Target desconhecido: {target_id}'}

                return {'ok': True, 'port': port}
            except Exception as e:
                return {'ok': False, 'error': str(e)}

    def disconnect_target(self, target_id: str) -> dict:
        with self._lock:
            try:
                if target_id == 'claude_code':
                    claude_code.disconnect()
                elif target_id == 'claude_desktop':
                    claude_desktop.disconnect()
                elif target_id == 'codex':
                    codex_mod.disconnect()
                else:
                    return {'ok': False, 'error': f'Target desconhecido: {target_id}'}
                return {'ok': True}
            except Exception as e:
                return {'ok': False, 'error': str(e)}

    def _preflight_active_provider(self) -> dict:
        """Check the active provider has a usable credential before switching.

        OAuth providers carry no API key by design (the CLI session is the
        credential) and ``env_key`` providers keep the key in the environment,
        so the guard must ask "is there a credential?" instead of "is there a
        stored api_key?".
        """
        model = cfg.get_active_model()
        provider = cfg.get_provider_for_model(model) if model else None
        if not provider:
            return {'ok': False, 'error': 'Selecione um modelo de um provedor salvo antes de ativar o AI Bridge.'}

        name = provider.get('name', 'selecionado')
        status = oauth.status(provider) or {}
        kind = str(status.get('kind') or '')
        has_credential = bool(
            status.get('has_key')
            or status.get('has_cookie')
            or (kind == 'oauth' and status.get('connected') is True)
        )
        if not has_credential:
            hint = status.get('hint') or 'informe uma chave, uma variável de ambiente ou faça login'
            return {'ok': False,
                    'error': f'O provedor {name} não tem credencial utilizável. {hint}'}

        result = self.test_provider(provider.get('base_url', ''),
                                    provider.get('api_key') or '', name)
        if not result.get('ok'):
            return {'ok': False, 'error': f"O provedor {name} não passou no teste: {result.get('error', 'falha de conexão')}"}
        return {'ok': True}

    def activate_target(self, target_id: str, mode: str) -> dict:
        """Switch client mode, apply supported configuration, and open the client."""
        try:
            if mode not in ('bridge', 'original'):
                return {'ok': False, 'error': 'Modo desconhecido.'}
            current = _target_state(target_id)
            if not current:
                return {'ok': False, 'error': f'Target desconhecido: {target_id}'}
            if not current.get('installed'):
                return {'ok': False, 'error': 'O aplicativo não foi detectado como instalado.'}

            if target_id == 'claude_desktop':
                already_in_mode = current.get('mode', 'original') == mode
            else:
                already_in_mode = bool(current.get('connected')) == (mode == 'bridge')

            # Do not switch a signed-in client into a broken route. Check the
            # selected provider first; this probe only requests its model list.
            if mode == 'bridge' and not already_in_mode:
                preflight = self._preflight_active_provider()
                if not preflight.get('ok'):
                    return {'ok': False, 'error': preflight.get('error', 'O provedor ativo não passou no teste de conexão.')}

            running = launchers.is_running(target_id)
            desktop_targets = ('claude_desktop', 'codex')
            # Clicking "Provedor padrão" again is also a recovery action for a
            # client whose process is alive but whose window is blank/stale.
            needs_restart = target_id in desktop_targets and running and (
                not already_in_mode or mode == 'original'
            )

            if not already_in_mode:
                result = self.connect_target(target_id) if mode == 'bridge' else self.disconnect_target(target_id)
                if not result.get('ok'):
                    return result

            # A mode switch is a single action. Restart gracefully when required;
            # never ask a second confirmation after the user has clicked the mode.
            try:
                launch_result = launchers.launch_target(target_id, restart=needs_restart)
            except Exception as launch_error:
                if not already_in_mode:
                    rollback_mode = 'original' if mode == 'bridge' else 'bridge'
                    rollback = self.disconnect_target(target_id) if rollback_mode == 'original' else self.connect_target(target_id)
                    if rollback.get('ok'):
                        return {'ok': False, 'error': f'Não foi possível reiniciar o aplicativo; a configuração anterior foi restaurada. Detalhe: {launch_error}'}
                    return {'ok': False, 'error': f'Falha ao reiniciar ({launch_error}) e ao restaurar o modo anterior ({rollback.get("error", "erro desconhecido")}). Verifique a configuração antes de continuar.'}
                return {'ok': False, 'error': f'Não foi possível reiniciar o aplicativo: {launch_error}'}
            action = 'Modo AI Bridge aplicado.' if mode == 'bridge' else 'Modo original restaurado.'
            if needs_restart and launch_result.get('restarted'):
                action += ' Aplicativo reiniciado para aplicar a troca.'
            elif needs_restart and not launch_result.get('restarted'):
                action += ' Configuração salva; o aplicativo foi aberto novamente.'
            return {
                'ok': True,
                'mode': mode,
                'launched': launch_result.get('launched', True),
                'restarted': launch_result.get('restarted', False),
                'message': action + ' Confirme a primeira chamada antes de considerar a conexão validada.',
            }
        except Exception as e:
            return {'ok': False, 'error': str(e)}

    # ── Legacy single-target shims (backward compat) ─────────────────────────

    def connect_claude(self) -> dict:
        return self.connect_target('claude_code')

    def disconnect_claude(self) -> dict:
        return self.disconnect_target('claude_code')

    # ── Tarefas (jobs) — leitura, cancelamento e prévia ─────────────────────

    def _job_store(self):
        from .agent_jobs import JobStore, default_db_path
        return JobStore(default_db_path())

    def get_jobs(self, limit: int = 50, state: str = None) -> dict:
        """Fila persistente (apenas metadados: sem prompt nem saída)."""
        from . import runtime

        try:
            jobs = self._job_store().list(state=state or None, limit=int(limit or 50))
        except Exception as exc:  # noqa: BLE001 - a UI precisa mostrar o erro
            return {'ok': False, 'error': str(exc)}
        return {'ok': True, 'count': len(jobs), 'jobs': jobs,
                'execution_enabled': runtime.execution_enabled()}

    def recover_jobs(self) -> dict:
        """Marca como `interrupted` os jobs de um processo que morreu.

        Chamado no início do app: sem isso, um job em `running` de uma sessão
        anterior ficaria preso para sempre na tela de Tarefas.
        """
        try:
            recovered = self._job_store().reclaim_expired()
        except Exception as exc:  # noqa: BLE001 - falha de recuperação não derruba o app
            return {'ok': False, 'error': str(exc), 'recovered': 0}
        return {'ok': True, 'recovered': recovered}

    def get_job(self, job_id: str) -> dict:
        try:
            return {'ok': True, 'job': self._job_store().get(str(job_id))}
        except KeyError:
            return {'ok': False, 'error': 'job não encontrado', 'id': str(job_id)}
        except Exception as exc:  # noqa: BLE001
            return {'ok': False, 'error': str(exc)}

    def cancel_job(self, job_id: str) -> dict:
        store = self._job_store()
        try:
            job = store.get(str(job_id))
        except KeyError:
            return {'ok': False, 'error': 'job não encontrado', 'id': str(job_id)}
        try:
            return {'ok': True, 'id': job['id'], 'state': store.cancel(str(job_id))}
        except ValueError as exc:
            return {'ok': False, 'id': job['id'], 'state': job['state'],
                    'error': f"não é possível cancelar job em '{job['state']}': {exc}"}

    def preview_agent_run(self, agent: str, mode: str, workspace: str, prompt: str,
                          timeout: int = 300, max_output: int = 200000) -> dict:
        """Monta o plano de execução e **não executa**.

        É o que a UI mostra antes de pedir aprovação humana: argv, cwd, limites
        e avisos. Com a execução desligada, `blocked_reason` explica o gate.
        """
        from . import agent_registry
        from .adapters import execution

        try:
            request = execution.prepare_request(
                agent, prompt, workspace, mode=mode,
                limits=execution.Limits(timeout_seconds=int(timeout),
                                        max_output_bytes=int(max_output)))
        except (ValueError, PermissionError, execution.Unsupported) as exc:
            # Mostra quais modos existem, para a UI não oferecer opção inválida.
            modes = {m: True for m in execution.supported_modes(str(agent))}
            return {'ok': False, 'error': str(exc), 'modes': modes}

        plan = agent_registry.launch_plan(agent, force=False)
        caps = agent_registry.probe_capabilities(agent, force=False)
        try:
            run_plan = execution.plan_run(request, plan, caps.get('flags', {}))
        except (ValueError, execution.Unsupported) as exc:
            return {'ok': False, 'error': str(exc), 'modes': caps.get('modes', {})}

        from . import execution_policy, runtime

        policy = runtime.current_policy()
        payload = run_plan.to_dict()
        payload['ok'] = True
        payload['prompt_bytes'] = len(prompt.encode('utf-8'))
        payload['modes'] = caps.get('modes', {})
        payload['execution_enabled'] = policy.allows()
        payload['policy_source'] = policy.source
        payload['policy_agents'] = list(policy.agents)
        payload['policy_workspace_roots'] = list(policy.workspace_roots)
        allowed, reason = execution_policy.check(
            policy, agent=agent, workspace=workspace,
            timeout=int(timeout), max_output=int(max_output))
        payload['policy_request_allowed'] = bool(allowed)
        payload['blocked_reason'] = '' if allowed else (
            reason or 'execução desativada: crie uma política de execução')
        return payload

    def provider_diagnostics(self) -> dict:
        """Situação de cada provedor sem chamar a API de inferência.

        Responde, na própria tela, o que o `providers check` responde na CLI:
        credencial válida/expirada/ausente, validade e URL do request.
        """
        import datetime as _dt

        from . import oauth

        rows = []
        for provider in cfg.get_providers():
            name = provider.get('name', '')
            protocol = provider.get('protocol') or 'chat'
            entry = {'name': name, 'protocol': protocol,
                     'base_url': provider.get('base_url', ''),
                     'models': len(provider.get('models') or []),
                     'credential': 'ausente', 'expires_at': '', 'auth': 'api_key'}
            if oauth.is_oauth(provider):
                source_name = str((provider.get('auth') or {}).get('source', ''))
                entry['auth'] = f'oauth:{source_name}'
                try:
                    token = oauth.get_source(source_name).load()
                except Exception:  # noqa: BLE001
                    token = None
                if token is None:
                    entry['credential'] = 'ausente'
                elif getattr(token, 'expired', lambda: False)():
                    entry['credential'] = 'expirada'
                else:
                    entry['credential'] = 'válida'
                expires = getattr(token, 'expires_at', 0) or 0
                if expires:
                    entry['expires_at'] = _dt.datetime.fromtimestamp(
                        expires).strftime('%Y-%m-%d %H:%M')
            else:
                key = cfg.get_api_key(name) or ''
                env_key = provider.get('env_key') or ''
                import os as _os
                if key:
                    entry['credential'] = 'chave no keyring'
                elif env_key and _os.environ.get(str(env_key)):
                    entry['credential'] = 'variável ' + str(env_key)
            suffix = {'anthropic': '/messages', 'responses': '/responses'}.get(
                protocol, '/chat/completions')
            entry['request_url'] = str(provider.get('base_url') or '').rstrip('/') + suffix
            rows.append(entry)
        return {'ok': True, 'providers': rows}

    def detected_sessions(self) -> dict:
        """Sessões de CLI já existentes na máquina (sem ler nem expor tokens).

        É o caminho mais curto para um provedor funcionando sem chave de API:
        quem já rodou `codex login` ou `claude` tem sessão válida em disco.
        """
        from . import oauth

        found = []
        for name, source in sorted(oauth.SOURCES.items()):
            try:
                token = source.load()
            except Exception:  # noqa: BLE001 - fonte ilegível não é erro fatal
                continue
            if token is None:
                continue
            found.append({
                'source': name,
                'label': source.label,
                'base_url': source.default_base_url,
                'protocol': source.default_protocol,
                'has_refresh': bool(getattr(token, 'refresh_token', '')),
            })
        return {'ok': True, 'sessions': found}

    def create_provider_from_session(self, source_name: str,
                                     provider_name: str = '') -> dict:
        """Cria (ou atualiza) um provedor a partir da sessão de CLI existente.

        Não pede chave: a credencial vem de `oauth` em tempo de requisição. Recusa
        quando não há sessão, para não criar um provedor que nunca vai autenticar.
        """
        from . import oauth

        try:
            source = oauth.get_source(source_name)
        except oauth.DestinationError as exc:
            return {'ok': False, 'error': str(exc)}
        try:
            token = source.load()
        except Exception as exc:  # noqa: BLE001
            return {'ok': False, 'error': f'não foi possível ler a sessão: {exc}'}
        if token is None:
            return {'ok': False,
                    'error': f'sem sessão para {source.label}: {source.login_hint}'}

        name = (provider_name or source_name).strip() or source_name
        models = [{'id': m, 'label': m} for m in getattr(source, 'default_models', ()) or ()]
        cfg.add_provider(name=name, base_url=source.default_base_url, api_key='',
                         models=models, auth={'kind': 'oauth', 'source': source.name},
                         protocol=source.default_protocol)

        # Provedor sem modelo não serve para nada: tenta descobrir e, se a API não
        # expõe /models (caso do backend do ChatGPT), devolve a orientação.
        discovered = {'ok': False, 'models': 0, 'hint': ''}
        try:
            found = self.fetch_models(name=name)
            if found.get('ok'):
                discovered = {'ok': True, 'models': len(found.get('models') or []),
                              'hint': ''}
            else:
                discovered = {'ok': False, 'models': 0,
                              'hint': str(found.get('error') or '')[:200]}
        except Exception as exc:  # noqa: BLE001 - descoberta é conveniência
            discovered = {'ok': False, 'models': 0, 'hint': f'{type(exc).__name__}: {exc}'}

        entry = cfg.get_provider(name) or {}
        total = len(entry.get('models') or [])

        # Sem modelos o provedor não atende. O backend do ChatGPT não expõe
        # /models, então usamos o modelo que a CLI do usuário já escolheu — um
        # identificador real, em uso, em vez de um inventado.
        model_source = 'api' if discovered['ok'] else ''
        if not total:
            from . import cli_models

            known = cli_models.models_for(source.name)
            if known:
                cfg.add_provider(name=name, base_url=source.default_base_url,
                                 api_key='', models=known,
                                 auth={'kind': 'oauth', 'source': source.name},
                                 protocol=source.default_protocol)
                total = len(known)
                model_source = 'cli-config'
                slugs = [item['id'] for item in known]
                discovered['hint'] = ('usando modelo(s) da CLI: ' + ', '.join(slugs[:3])
                                      + ('…' if len(slugs) > 3 else ''))

        return {'ok': True, 'name': name, 'label': source.label,
                'base_url': source.default_base_url,
                'protocol': source.default_protocol, 'models': total,
                'model_source': model_source, 'discovery': discovered}

    def execution_policy_status(self) -> dict:
        """Estado do gate, com o que falta para habilitar."""
        from . import execution_policy, runtime

        policy = runtime.current_policy(refresh=True)
        return {
            'ok': True,
            'enabled': policy.allows(),
            'reason': policy.reason,
            'agents': list(policy.agents),
            'workspace_roots': list(policy.workspace_roots),
            'expires_at': policy.expires_at,
            'max_timeout_seconds': policy.max_timeout_seconds,
            'source': policy.source,
            'path': str(execution_policy._policy_path()),
        }

    def create_execution_policy(self, agents=None, roots=None, days: int = 7,
                                max_timeout_seconds: int = 300,
                                approved: bool = False) -> dict:
        """Cria a política de execução **somente** com autorização humana explícita.

        Sem isso o usuário teria de escrever um JSON à mão em `~/.ai-bridge` para
        sair do estado desligado — foi o atrito que travou o uso real.
        """
        from datetime import date, timedelta

        from . import execution_policy, runtime

        if not approved:
            return {'ok': False,
                    'error': 'autorização humana obrigatória: marque "Autorizo criar esta política"'}
        names = [str(item).strip() for item in (agents or []) if str(item).strip()]
        if not names:
            return {'ok': False, 'error': 'escolha ao menos um agente'}

        try:
            known = {entry['id'] for entry in self.get_agents().get('agents', [])
                     if entry.get('state') == 'discovered'}
        except Exception:  # noqa: BLE001 - sem descoberta, valida só o formato
            known = set(names)
        unknown = [name for name in names if known and name not in known]
        if unknown:
            return {'ok': False, 'error': 'agente não descoberto: ' + ', '.join(unknown)}

        folders = []
        for item in (roots or []):
            path = Path(str(item)).expanduser()
            if not path.is_absolute():
                return {'ok': False, 'error': f'diretório precisa ser absoluto: {item}'}
            if not path.is_dir():
                return {'ok': False, 'error': f'diretório não existe: {item}'}
            folders.append(str(path.resolve()))
        if not folders:
            return {'ok': False, 'error': 'autorize ao menos um diretório'}

        days = int(days or 0)
        if not 1 <= days <= 90:
            return {'ok': False, 'error': 'validade deve ficar entre 1 e 90 dias'}
        timeout = int(max_timeout_seconds or 0)
        if not 30 <= timeout <= execution_policy.MAX_TIMEOUT_CEILING:
            return {'ok': False, 'error': 'timeout fora do limite da política'}

        payload = {
            'schema': execution_policy.SCHEMA,
            'enabled': True,
            'agents': names,
            'workspace_roots': folders,
            'max_timeout_seconds': timeout,
            'max_output_bytes': 200_000,
            'max_concurrent': 1,
            'max_queue': 50,
            'expires_at': (date.today() + timedelta(days=days)).isoformat(),
        }
        target = execution_policy._policy_path()
        target.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        temp = target.with_name(target.name + '.tmp')
        import json as _json
        import os as _os
        descriptor = _os.open(temp, _os.O_WRONLY | _os.O_CREAT | _os.O_TRUNC, 0o600)
        with _os.fdopen(descriptor, 'w', encoding='utf-8') as handle:
            handle.write(_json.dumps(payload, indent=2))
        temp.replace(target)

        policy = runtime.current_policy(refresh=True)
        return {'ok': True, 'path': str(target), 'enabled': policy.allows(),
                'expires_at': policy.expires_at, 'agents': list(policy.agents),
                'workspace_roots': list(policy.workspace_roots),
                'reason': policy.reason}

    def submit_agent_run(self, agent: str, mode: str, workspace: str, prompt: str,
                         approved: bool = False, timeout: int = 0,
                         max_output: int = 0) -> dict:
        """Única porta de execução: exige política e aprovação humana explícita."""
        from . import runtime

        return runtime.submit(agent, mode, workspace, prompt, approved=approved,
                              timeout=timeout, max_output=max_output)

    # ── Revisão, consenso, workflow e handoff (F6 backend) ──────────────────

    @staticmethod
    def _items(payload, key: str):
        """Aceita string JSON ou lista já decodificada."""
        if isinstance(payload, str):
            import json

            payload = json.loads(payload)
        if isinstance(payload, dict):
            payload = payload.get(key)
        if not isinstance(payload, list):
            raise ValueError(f'lista de {key} esperada')
        return payload

    def analyze_review(self, findings, workspace: str = ''):
        """Deduplica, verifica linhas e devolve o relatório de revisão."""
        from . import review

        try:
            items = self._items(findings, 'findings')
            result = review.analyze(items, workspace or None)
        except (ValueError, TypeError) as exc:
            return {'ok': False, 'error': str(exc)}
        return {'ok': True, **result, 'markdown': review.render(result)}

    def synthesize_consensus(self, opinions, workspace: str = ''):
        """Sintetiza opiniões independentes; nunca aprova por maioria."""
        from . import consensus

        try:
            items = self._items(opinions, 'opinions')
            result = consensus.synthesize(items, workspace=workspace or None)
            consensus.validate_result(result)
        except (ValueError, TypeError) as exc:
            return {'ok': False, 'error': str(exc)}
        return {'ok': True, **result, 'markdown': consensus.render(result)}

    def plan_workflow(self, spec):
        """Valida o DAG e devolve ondas; nunca executa."""
        from . import workflow

        try:
            if isinstance(spec, str):
                import json

                spec = json.loads(spec)
            normalized = workflow.normalize(spec)
            plan = workflow.plan(normalized)
        except (ValueError, TypeError) as exc:
            return {'ok': False, 'error': str(exc)}
        return {'ok': True, **plan, 'markdown': workflow.render(plan)}

    def export_handoff(self, objective: str, workspace: str, decisions=None,
                       pending=None, tests=None, references=None,
                       allowed_files=None):
        """Monta e grava um handoff redigido em `~/.ai-bridge/handoffs`."""
        import os
        import time
        from pathlib import Path

        from . import context_exchange as cx

        root = Path(workspace or '.')
        if not root.is_dir():
            return {'ok': False, 'error': f'workspace inválido: {workspace}'}
        try:
            payload = cx.build(objective, root,
                               decisions=decisions or (), pending=pending or (),
                               tests=tests or (), references=references or (),
                               allowed_files=allowed_files or ())
        except ValueError as exc:
            return {'ok': False, 'error': str(exc)}

        folder = cx.handoff_path()
        folder.mkdir(parents=True, exist_ok=True)
        target = folder / f'handoff-{int(time.time())}.json'
        target.write_text(cx.to_json(payload), encoding='utf-8')
        try:
            os.chmod(target, 0o600)
        except OSError:
            pass
        return {'ok': True, 'path': str(target), 'summary': cx.summary(payload)}

    # ── R2: resultados opcionais ────────────────────────────────────────────
    def session_kinds(self) -> dict:
        """R2: tipos de sessão e o que NÃO é retomada nativa."""
        from . import session_kinds as kinds_mod

        try:
            return kinds_mod.kinds()
        except Exception as exc:      # noqa: BLE001 - a UI mostra o motivo
            return {'ok': False, 'error': f'falha ao ler os tipos de sessão: {exc}'}

    def results_status(self) -> dict:
        from . import task_results

        try:
            return task_results.status()
        except Exception as exc:      # noqa: BLE001 - a UI mostra o motivo
            return {'ok': False, 'error': f'falha ao ler os resultados: {exc}'}

    def results_list(self) -> dict:
        from . import task_results

        try:
            itens = task_results.listing()
        except Exception as exc:      # noqa: BLE001
            return {'ok': False, 'error': f'falha ao listar: {exc}'}
        return {'ok': True, 'count': len(itens), 'items': itens}

    def results_read(self, result_id: str) -> dict:
        from . import task_results

        try:
            return {'ok': True, **task_results.read(result_id)}
        except task_results.NotFound:
            return {'ok': False, 'error': f'resultado não encontrado: {result_id}'}
        except task_results.ResultsError as exc:
            return {'ok': False, 'error': str(exc), 'reason': exc.reason}

    def results_delete(self, result_id: str = '', older_than: int = None,
                       everything: bool = False) -> dict:
        from . import task_results

        try:
            if everything or older_than is not None:
                quantos = task_results.delete_batch(older_than_days=older_than,
                                                    everything=everything)
                return {'ok': True, 'deleted': quantos}
            if not result_id:
                return {'ok': False, 'error': 'informe um id, older_than ou everything'}
            apagado = task_results.delete(result_id)
            return {'ok': apagado, 'deleted': 1 if apagado else 0}
        except task_results.ResultsError as exc:
            return {'ok': False, 'error': str(exc), 'reason': exc.reason}

    def results_export(self, result_id: str) -> dict:
        from . import task_results

        try:
            return {'ok': True, 'export': task_results.export(result_id)}
        except task_results.NotFound:
            return {'ok': False, 'error': f'resultado não encontrado: {result_id}'}
        except task_results.ResultsError as exc:
            return {'ok': False, 'error': str(exc), 'reason': exc.reason}

    def results_set_enabled(self, enabled: bool) -> dict:
        from . import task_results

        try:
            task_results.set_enabled(bool(enabled))
        except task_results.ResultsError as exc:
            return {'ok': False, 'error': str(exc)}
        return {'ok': True, 'enabled': task_results.enabled()}

    def auth_status(self) -> dict:
        """Estado dos tokens de acesso ao proxy (R1). Nunca devolve segredo."""
        from . import proxy_auth

        try:
            return proxy_auth.status()
        except Exception as exc:      # noqa: BLE001 - a UI precisa mostrar o erro
            return {'ok': False, 'error': f'falha ao ler os tokens: {exc}'}

    def auth_create_token(self, name: str, scopes=None, days: int = 0) -> dict:
        """Cria um token; o segredo volta UMA vez para o usuário copiar."""
        import time as _time

        from . import proxy_auth

        expira = None
        if days:
            try:
                dias = int(days)
            except (TypeError, ValueError):
                return {'ok': False, 'error': 'validade inválida'}
            if not 1 <= dias <= 365:
                return {'ok': False, 'error': 'validade precisa estar entre 1 e 365 dias'}
            expira = _time.time() + dias * 86400
        try:
            criado = proxy_auth.create(name, scopes=scopes or None, expires_at=expira)
        except ValueError as exc:
            return {'ok': False, 'error': str(exc)}
        return {'ok': True, **criado}

    def auth_revoke_token(self, name: str) -> dict:
        from . import proxy_auth

        if not proxy_auth.revoke(name):
            return {'ok': False, 'error': f'token não encontrado: {name}'}
        return {'ok': True, 'revoked': name}

    def auth_rotate_token(self, name: str, scopes=None) -> dict:
        from . import proxy_auth

        try:
            criado = proxy_auth.rotate(name, scopes=scopes or None)
        except ValueError as exc:
            return {'ok': False, 'error': str(exc)}
        return {'ok': True, **criado}

    def get_mcp_status(self) -> dict:
        """Estado do servidor MCP embutido — não abre transporte nem executa nada."""
        from . import mcp_server

        try:
            return mcp_server.catalog()
        except Exception as exc:  # noqa: BLE001 - a UI precisa mostrar o erro
            return {'ok': False, 'error': str(exc)}

    def get_workspaces(self) -> dict:
        """Workspaces autorizados, com estado git somente leitura."""
        from . import workspaces

        try:
            items = workspaces.listing()
        except Exception as exc:  # noqa: BLE001 - a UI mostra o erro
            return {'ok': False, 'error': str(exc)}
        return {'ok': True, 'count': len(items), 'workspaces': items}

    def add_workspace(self, path: str, label: str = '') -> dict:
        from . import workspaces

        try:
            entry = workspaces.add(path, label=label)
        except workspaces.WorkspaceError as exc:
            return {'ok': False, 'error': str(exc)}
        return {'ok': True, 'workspace': entry}

    def remove_workspace(self, path: str) -> dict:
        from . import workspaces

        try:
            workspaces.remove(path)
        except workspaces.WorkspaceError as exc:
            return {'ok': False, 'error': str(exc)}
        return {'ok': True}

    # ── Presets ──────────────────────────────────────────────────────────────

    def get_presets(self) -> dict:
        return {'ok': True, 'presets': _PRESETS}

    def get_catalog(self) -> dict:
        """Menu de provedores para a UI: assinaturas OAuth, API keys e custom."""
        return {'ok': True, 'catalog': CATALOG}

    def record_provider_test(self, name: str, result: dict) -> dict:
        """Persist only the redacted result shown by the provider screen."""
        try:
            saved = cfg.set_provider_test(str(name or ''), result)
        except Exception as exc:  # noqa: BLE001 - UI reports persistence failure
            return {'ok': False, 'error': f'Não foi possível salvar o diagnóstico: {exc}'}
        return {'ok': saved}

    # ── Agentes (descoberta read-only) ───────────────────────────────────────


    # ── Instalação facilitada das CLIs (R6/R4) ─────────────────────────────
    # Só comando, URL e estado. Nada de segredo, nada de execução implícita.

    def agent_install_command(self, agent_id: str) -> dict:
        """Comando oficial de instalação da plataforma atual (para exibir/copiar)."""
        from . import agent_registry

        try:
            return agent_registry.install_plan(agent_id)
        except Exception as exc:      # noqa: BLE001 - a UI precisa mostrar o motivo
            return {'ok': False, 'id': agent_id, 'error': f'falha ao montar o comando: {exc}'}

    def agent_login_command(self, agent_id: str) -> dict:
        """Comando oficial de login (interativo). O app abre a CLI, não conduz."""
        from . import agent_registry

        try:
            return agent_registry.login_plan(agent_id)
        except Exception as exc:      # noqa: BLE001
            return {'ok': False, 'id': agent_id, 'error': f'falha ao montar o login: {exc}'}

    def run_agent_install(self, agent_id: str, confirm: bool = False) -> dict:
        """Roda o instalador oficial com argv fixo, `shell=False`, sem elevação.

        Nunca marca nada como instalado: quem decide é a descoberta seguinte, que procura
        o binário de novo. Código 0 do instalador não é prova de instalação.
        """
        from . import agent_registry

        if not confirm:
            return {'ok': False, 'id': agent_id, 'error': 'confirmação explícita necessária',
                    'executed': False}
        plano = agent_registry.install_plan(agent_id)
        if plano.get('kind') != 'executable':
            return {'ok': False, 'id': agent_id, 'executed': False,
                    'error': 'este comando não é executável pelo app: '
                             + (plano.get('reason') or plano.get('kind') or 'sem comando'),
                    'kind': plano.get('kind'), 'script': plano.get('script', '')}
        if not plano.get('available'):
            return {'ok': False, 'id': agent_id, 'executed': False,
                    'error': plano.get('reason') or 'programa do instalador ausente',
                    'argv': plano.get('argv')}
        argv = list(plano['argv'])
        try:
            proc = subprocess.run(argv, capture_output=True, text=True, shell=False,
                                  timeout=INSTALL_TIMEOUT_SECONDS, encoding='utf-8',
                                  errors='replace')
        except subprocess.TimeoutExpired:
            return {'ok': False, 'id': agent_id, 'executed': True, 'exit_code': None,
                    'error': f'instalador excedeu {INSTALL_TIMEOUT_SECONDS}s',
                    'installed': False}
        except OSError as exc:
            return {'ok': False, 'id': agent_id, 'executed': True, 'exit_code': None,
                    'error': f'falha ao iniciar o instalador: {exc}', 'installed': False}
        saida = ((proc.stdout or '') + (proc.stderr or '')).strip()
        return {'ok': proc.returncode == 0, 'id': agent_id, 'executed': True,
                'exit_code': proc.returncode, 'output_tail': saida[-800:],
                # Instalar não instala: o binário pode ter ido para outro PATH.
                'installed': False,
                'next': 'clique em Verificar para procurar o binário de novo'}

    def open_agent_login(self, agent_id: str, confirm: bool = False) -> dict:
        """Abre a CLI de login em um terminal próprio e devolve o controle.

        Interativo por definição: não lemos stdout, não capturamos senha, não gravamos
        sessão. O login fica com a pessoa e com a CLI.
        """
        from . import agent_registry

        if not confirm:
            return {'ok': False, 'id': agent_id, 'error': 'confirmação explícita necessária',
                    'opened': False}
        plano = agent_registry.login_plan(agent_id)
        if plano.get('kind') != 'interactive':
            return {'ok': False, 'id': agent_id, 'opened': False,
                    'error': plano.get('note') or plano.get('reason') or 'sem login oficial',
                    'argv': []}
        if not plano.get('available'):
            return {'ok': False, 'id': agent_id, 'opened': False,
                    'error': plano.get('reason') or 'CLI ausente no PATH'}
        argv = list(plano['argv'])
        try:
            if sys.platform == 'win32':
                flags = getattr(subprocess, 'CREATE_NEW_CONSOLE', 0)
                subprocess.Popen(argv, shell=False, creationflags=flags,
                                 close_fds=True)
            else:
                # Caminho resolvido, não o nome: o Popen não deve depender do PATH de novo.
                terminal = next((caminho for caminho in
                                 (shutil.which(nome) for nome in ('x-terminal-emulator',
                                                                  'gnome-terminal',
                                                                  'konsole', 'xterm'))
                                 if caminho), '')
                if not terminal:
                    return {'ok': False, 'id': agent_id, 'opened': False,
                            'error': 'nenhum terminal disponível; rode no seu shell',
                            'argv': argv}
                subprocess.Popen([terminal, '-e', *argv], shell=False, close_fds=True)
        except OSError as exc:
            return {'ok': False, 'id': agent_id, 'opened': False,
                    'error': f'falha ao abrir o terminal: {exc}', 'argv': argv}
        return {'ok': True, 'id': agent_id, 'opened': True, 'argv': argv,
                'note': 'conclua o login na janela aberta; nada é capturado aqui'}

    def get_agents(self, force: bool = False) -> dict:
        """Descobre CLIs de agentes instaladas. Nunca executa uma tarefa.

        Retorna estados separados (instalado / autenticado / conectado /
        testado) para que a UI não confunda presença com funcionamento.
        """
        from . import agent_registry

        try:
            payload = agent_registry.discover(force=bool(force))
        except Exception as exc:  # noqa: BLE001 - a UI precisa mostrar o erro
            return {'ok': False, 'schema': agent_registry.SCHEMA,
                    'error': f'falha na descoberta de agentes: {exc}'}
        return self._annotate_executable(payload)


    def _annotate_executable(self, payload: dict) -> dict:
        """Quantos agentes a política atual realmente autoriza a executar.

        `counts.executable` era constante 0 ("execução desligada nesta versão").
        Com a política podendo existir, o número tem que sair dela — senão o KPI
        repete a mentira que a rodada 33 corrigiu nos textos.
        """
        try:
            from . import agents as agents_mod

            policy = self.execution_policy_status()
            allowed = set(policy.get('agents') or []) if policy.get('enabled') else set()
            runnable = {agent['id'] for agent in payload.get('agents') or []
                        if agent.get('installed')}
            executaveis = sorted(runnable & allowed & set(agents_mod.COMMANDS))
            for agent in payload.get('agents') or []:
                agent['executable_now'] = agent.get('id') in executaveis
            counts = dict(payload.get('counts') or {})
            counts['executable'] = len(executaveis)
            payload = {**payload, 'counts': counts,
                       'executable_agents': executaveis}
            return payload
        except Exception:      # noqa: BLE001 - anotação é conveniência
            return payload

    def probe_agent_capabilities(self, agent_id: str) -> dict:
        """Lê o `--help` da CLI instalada e reporta o que ela realmente oferece.

        Somente leitura: execução continua desativada e flags de bypass de
        permissão nunca são adotadas (apenas registradas).
        """
        from . import agent_registry

        try:
            return agent_registry.probe_capabilities(str(agent_id))
        except Exception as exc:  # noqa: BLE001 - a UI precisa mostrar o erro
            return {'ok': False, 'error': f'falha ao verificar capacidades: {exc}'}

    # ── Descoberta automática de modelos ─────────────────────────────────────

    def fetch_models(self, name: str = '', base_url: str = '', api_key: str = '',
                     env_key: str = '', auth: dict = None) -> dict:
        """Busca os modelos no endpoint do provedor (salvo ou em rascunho)."""
        from . import discovery

        provider = cfg.get_provider(name) if name else None
        if provider is None:
            provider = {
                'name': name or 'adhoc',
                'base_url': (base_url or '').strip(),
                'api_key': (api_key or '').strip(),
                'env_key': (env_key or '').strip(),
                'auth': auth or None,
                'models': [],
            }
        if oauth.is_oauth(provider) and str((provider.get('auth') or {}).get('source')) == 'codex':
            return {'ok': False, 'error': (
                'O backend do ChatGPT não expõe /models. Use a lista do preset '
                'Codex (gpt-6-luna, gpt-5.6-luna, gpt-reserve) ou edite os modelos à mão.'
            )}
        try:
            resolved = oauth.resolve(provider)
        except oauth.MissingCredentials as exc:
            return {'ok': False, 'error': str(exc)}
        except Exception as exc:  # noqa: BLE001 - surfaced in the UI
            return {'ok': False, 'error': str(exc)}

        headers = dict(resolved.headers)
        key = (api_key or provider.get('api_key') or '').strip()
        if not key and provider.get('env_key'):
            import os
            key = os.environ.get(str(provider['env_key']), '')
        # A API Anthropic por chave usa x-api-key, não Authorization.
        if 'anthropic.com' in resolved.base_url and key:
            headers.pop('Authorization', None)
            headers['x-api-key'] = key
            headers['anthropic-version'] = headers.get('anthropic-version', '2023-06-01')

        result = discovery.fetch_models(resolved.base_url, headers, provider['name'])
        if result.get('ok'):
            result['base_url'] = resolved.base_url
            result['protocol'] = resolved.protocol
        return result


    # ── Importação do DeepSeek Harness ───────────────────────────────────────

    def get_dsh_providers(self) -> dict:
        """Lista os provedores configurados no perfil do DeepSeek Harness."""
        try:
            from . import dsh_import
            found = dsh_import.read_providers()
        except Exception as exc:  # noqa: BLE001 - surfaced in the UI
            return {'ok': False, 'error': str(exc)}
        existing = {provider['name'] for provider in cfg.get_providers()}
        for item in found:
            item['env_available'] = dsh_import.env_available(item['env_key'])
            item['already'] = item['name'] in existing
            item['model_count'] = len(item['models'])
        return {'ok': True, 'providers': found}

    def import_dsh_providers(self, names: list = None) -> dict:
        """Cria provedores no AI Bridge a partir do perfil do DeepSeek Harness.

        Usa ``apiKeyEnv`` como ``env_key`` (a chave continua só no ambiente).
        """
        data = self.get_dsh_providers()
        if not data.get('ok'):
            return data
        wanted = set(names or [])
        imported, skipped, auto = [], [], {}
        for item in data['providers']:
            if wanted and item['name'] not in wanted:
                continue
            if item['already']:
                skipped.append({'name': item['name'], 'reason': 'já existe no AI Bridge'})
                continue
            if not item['models']:
                skipped.append({'name': item['name'], 'reason': 'sem modelos no DSH'})
                continue
            cfg.add_provider(item['name'], item['base_url'], '', item['models'],
                             env_key=item['env_key'] or None)
            # Depois de criado, tenta buscar a lista real no endpoint do provedor.
            try:
                fetched = self.fetch_models(item['name'])
            except Exception:  # noqa: BLE001 - import não pode falhar por rede
                fetched = {'ok': False}
            if fetched.get('ok') and fetched.get('models'):
                cfg.add_provider(item['name'], item['base_url'], '', fetched['models'],
                                 env_key=item['env_key'] or None)
                auto[item['name']] = fetched['total']
            imported.append(item['name'])
        self._sync_connected_targets()
        return {'ok': True, 'imported': imported, 'skipped': skipped, 'auto_models': auto}
