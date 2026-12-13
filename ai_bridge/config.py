import json
import logging
import os
import tempfile
import time
import shutil
from datetime import datetime, timezone
from pathlib import Path
from typing import Optional

_keyring_error: str = ''

try:
    import keyring
    import keyring.errors
    _KEYRING_AVAILABLE = True
except ImportError as e:
    _KEYRING_AVAILABLE = False
    _keyring_error = str(e)
    logging.getLogger(__name__).warning(
        'keyring not available — API keys will NOT be persisted: %s', e
    )

log = logging.getLogger(__name__)

CONFIG_ENV = 'AI_BRIDGE_CONFIG'


def _config_file() -> Path:
    """Arquivo de configuração: `AI_BRIDGE_CONFIG` permite perfil alternativo.

    Serve para testar o app com uma configuração descartável (e para quem quer
    perfis separados) sem tocar no `~/.ai-bridge/config.json` real.
    """
    override = os.environ.get(CONFIG_ENV)
    return Path(override).expanduser() if override else CONFIG_FILE


CONFIG_DIR = Path.home() / '.ai-bridge'
CONFIG_FILE = CONFIG_DIR / 'config.json'
DEFAULT_PORT = 38771
_KEYRING_SERVICE = 'ai-bridge'


def _default() -> dict:
    return {'providers': [], 'port': DEFAULT_PORT}


ROUTING_DEFAULTS = {
    # Fallback é opt-in: por padrão só o provedor escolhido é tentado.
    'allow_fallback': False,
    'max_attempts': 1,
}
MAX_ROUTING_ATTEMPTS = 5


def get_routing_policy() -> dict:
    """Política de roteamento efetiva, com padrões garantidos e teto."""
    data = load()
    stored = data.get('routing') if isinstance(data.get('routing'), dict) else {}
    policy = dict(ROUTING_DEFAULTS)
    policy['allow_fallback'] = stored.get('allow_fallback') is True
    try:
        attempts = int(stored.get('max_attempts', 1))
    except (TypeError, ValueError):
        attempts = 1
    policy['max_attempts'] = max(1, min(attempts, MAX_ROUTING_ATTEMPTS))
    if not policy['allow_fallback']:
        policy['max_attempts'] = 1
    return policy


SETTINGS_DEFAULTS = {
    'close_to_tray': False,
    'start_with_windows': False,
    'start_minimized': False,
}


def load() -> dict:
    path = _config_file()
    if not path.exists():
        return _default()
    try:
        data = json.loads(path.read_text('utf-8'))
    except Exception:
        # Configuração corrompida: preserva o arquivo para diagnóstico em vez de
        # apagá-lo silenciosamente, e segue com os padrões.
        try:
            backup = path.with_name(f'config.corrupt-{int(time.time())}.json')
            path.replace(backup)
            log.error('config: JSON inválido; arquivo preservado em %s', backup.name)
        except OSError:
            log.error('config: JSON inválido e não foi possível preservar o arquivo')
        return _default()
    if not isinstance(data, dict):
        log.error('config: conteúdo inesperado; usando padrões')
        return _default()
    return data


def get_settings() -> dict:
    """Preferências de desktop com padrões garantidos."""
    data = load()
    stored = data.get('settings') if isinstance(data.get('settings'), dict) else {}
    merged = dict(SETTINGS_DEFAULTS)
    merged.update({k: v for k, v in stored.items() if k in SETTINGS_DEFAULTS})
    return merged


def update_settings(**changes) -> dict:
    settings = get_settings()
    for key, value in changes.items():
        if key in SETTINGS_DEFAULTS:
            settings[key] = bool(value) if isinstance(SETTINGS_DEFAULTS[key], bool) else value
    data = load()
    data['settings'] = settings
    save(data)
    return settings


CREDENTIAL_MODE = 0o600


def save(data: dict):
    """Grava a configuração de forma atômica e restrita.

    O arquivo pode carregar `client_secret` de provider OAuth: nascer com o
    umask do processo o deixaria legível por outros usuários. O temporário vem
    de `mkstemp` (nome único, 0600), em vez de `.tmp-<pid>` previsível.
    """
    target = _config_file()
    target.parent.mkdir(parents=True, exist_ok=True)
    payload = json.dumps(data, indent=2, ensure_ascii=False)
    descriptor, tmp_name = tempfile.mkstemp(prefix='.tmp-', dir=str(target.parent))
    tmp = Path(tmp_name)
    try:
        with os.fdopen(descriptor, 'w', encoding='utf-8') as handle:
            handle.write(payload)
        try:
            os.chmod(tmp, CREDENTIAL_MODE)
        except OSError:
            pass
        tmp.replace(target)
    except BaseException:
        try:
            tmp.unlink(missing_ok=True)
        except OSError:
            pass
        raise


# ─── Keyring helpers ────────────────────────────────────────────────────────

def _set_key(name: str, api_key: str):
    if not _KEYRING_AVAILABLE:
        return False
    try:
        keyring.set_password(_KEYRING_SERVICE, name, api_key)
        return True
    except Exception as e:
        log.warning('keyring: could not save key for %r: %s', name, e)
        return False


def _get_key(name: str) -> str:
    if not _KEYRING_AVAILABLE:
        return ''
    try:
        return keyring.get_password(_KEYRING_SERVICE, name) or ''
    except Exception:
        return ''


def _delete_key(name: str):
    if not _KEYRING_AVAILABLE:
        return
    try:
        keyring.delete_password(_KEYRING_SERVICE, name)
    except Exception:
        pass


def _migrate_legacy_keys(data: dict) -> bool:
    """Move plaintext api_key fields from JSON into the system keyring.
    Returns True if any migration occurred (caller should re-save)."""
    migrated = False
    for p in data.get('providers', []):
        if 'api_key' in p:
            key = p.get('api_key')
            if key and _set_key(p['name'], key) is False:
                log.error('keyring indisponível; chave legada preservada para evitar perda')
                continue
            p.pop('api_key', None)
            migrated = True
    return migrated


def _migrate_escaped_model_lines(data: dict) -> bool:
    """Repair model lists pasted with literal \\n separators instead of actual newlines."""
    changed = False
    for provider in data.get('providers', []):
        repaired = []
        for model in provider.get('models', []):
            model_id = str(model.get('id', ''))
            label = str(model.get('label', model_id))
            if r'\n' in model_id and label == model_id:
                parts = [part.strip() for part in model_id.split(r'\n') if part.strip()]
                if len(parts) > 1:
                    repaired.extend({'id': part, 'label': part} for part in parts)
                    changed = True
                    continue
            repaired.append(model)
        provider['models'] = repaired
    if changed:
        selected = data.get('active_model', '')
        for provider in data.get('providers', []):
            prefix = provider.get('name', '') + '/'
            if selected.startswith(prefix) and r'\n' in selected:
                first = selected[len(prefix):].split(r'\n', 1)[0].strip()
                data['active_model'] = prefix + first
                break
    return changed


def _normalize_models(models) -> list:
    """Return one clean model entry per upstream ID for UI and routing.

    Older imports were able to persist duplicate model rows even though new
    saves are deduplicated.  Normalize at the read boundary as well, so a
    legacy config cannot produce duplicate cards or picker options.
    """
    normalized = []
    seen = set()
    for model in models or []:
        if isinstance(model, str):
            model = {'id': model, 'label': model}
        if not isinstance(model, dict):
            continue
        model_id = str(model.get('id', '')).strip()
        if not model_id or model_id in seen:
            continue
        seen.add(model_id)
        normalized.append({
            'id': model_id,
            'label': str(model.get('label') or model_id).strip() or model_id,
        })
    return normalized


def _normalize_last_test(value) -> Optional[dict]:
    """Expose only the bounded diagnostic shape accepted by the UI."""
    if not isinstance(value, dict):
        return None
    record = {'ok': value.get('ok') is True}
    for key, limit in (('tested_at', 40), ('verification', 40), ('message', 220)):
        item = value.get(key)
        if item is not None:
            record[key] = str(item)[:limit]
    count = value.get('models_count')
    if isinstance(count, int) and count >= 0:
        record['models_count'] = count
    return record


# ─── Public API ─────────────────────────────────────────────────────────────

def get_providers() -> list:
    data = load()
    providers = data.get('providers', [])

    if any('api_key' in p for p in providers) and _migrate_legacy_keys(data):
        # Complete the existing keyring migration before creating any backup,
        # so a backup never duplicates plaintext API credentials.
        save(data)
        providers = data.get('providers', [])

    if _migrate_escaped_model_lines(data):
        # Do not create a second plaintext backup while a legacy key is still
        # present because the keyring was unavailable. The model repair will be
        # exposed in memory and persisted on a later safe migration.
        if any('api_key' in p for p in data.get('providers', [])):
            providers = data.get('providers', [])
        else:
            current = _config_file()
            if current.is_file():
                backup = current.with_name('config.json.ai-bridge-models-backup.json')
                if not backup.exists():
                    shutil.copy2(current, backup)
            save(data)
            providers = data.get('providers', [])

    # OAuth providers carry no API key: the credential comes from oauth.resolve().
    def _public(provider: dict) -> dict:
        auth = provider.get('auth') or {}
        kind = str(auth.get('kind', '')).lower()
        if kind == 'oauth':
            return {**provider, 'api_key': '', 'cookie': ''}
        if kind == 'cookie':
            return {**provider, 'api_key': '', 'cookie': _get_key(_cookie_key(provider['name']))}
        return {**provider, 'api_key': _get_key(provider['name']), 'cookie': ''}

    result = []
    for provider in providers:
        public = _public(provider)
        public['models'] = _normalize_models(public.get('models'))
        public['last_test'] = _normalize_last_test(public.get('last_test'))
        result.append(public)
    return result


def get_provider(name: str) -> Optional[dict]:
    """Return one provider (with its api_key when it is API-key based)."""
    for provider in get_providers():
        if provider['name'] == name:
            return provider
    return None



def get_api_key(name: str) -> str:
    """Return the stored API key for a provider, or '' if not found."""
    return _get_key(name)


def _cookie_key(name: str) -> str:
    return f'cookie::{name}'


def get_cookie(name: str) -> str:
    """Cookie de sessão (opt-in) guardado no keyring, nunca no JSON."""
    return _get_key(_cookie_key(name))


def get_port() -> int:
    return load().get('port', DEFAULT_PORT)


def add_provider(name: str, base_url: str, api_key: str, models: list,
                 auth: Optional[dict] = None, protocol: Optional[str] = None,
                 env_key: Optional[str] = None, cookie: Optional[str] = None):
    """Create/update a provider.

    ``auth`` (e.g. ``{'kind': 'oauth', 'source': 'codex'}``) turns the provider
    into an OAuth one; in that case no API key is stored. ``protocol`` forces
    the upstream wire format (``chat``, ``responses`` or ``anthropic``).
    ``env_key`` names an environment variable holding the key (DSH style), used
    when no key is kept in the keyring.
    """
    kind = str((auth or {}).get('kind', '')).lower()
    if kind == 'oauth':
        _delete_key(name)
        api_key = ''
        cookie = None
    elif kind == 'cookie':
        _delete_key(name)
        api_key = ''
        if cookie:
            _set_key(_cookie_key(name), cookie)
        else:
            # em branco na edição = manter o cookie existente
            cookie = None
    else:
        auth = None
        cookie = None
    if api_key:
        _set_key(name, api_key)
    # Model discovery/import can be repeated safely. Store one entry per
    # upstream ID so provider cards and client pickers stay honest.
    normalized_models = []
    seen_model_ids = set()
    for model in models or []:
        if isinstance(model, str):
            model = {'id': model, 'label': model}
        if not isinstance(model, dict):
            continue
        model_id = str(model.get('id', '')).strip()
        if not model_id or model_id in seen_model_ids:
            continue
        seen_model_ids.add(model_id)
        normalized_models.append({
            'id': model_id,
            'label': str(model.get('label') or model_id).strip() or model_id,
        })
    data = load()
    providers = [p for p in data.get('providers', []) if p['name'] != name]
    entry = {
        'name': name,
        'base_url': (base_url or '').rstrip('/'),
        'models': normalized_models,
        # api_key stored in system keyring, not here
    }
    if auth:
        entry['auth'] = dict(auth)
    if protocol:
        entry['protocol'] = protocol
    if env_key:
        entry['env_key'] = env_key
    providers.append(entry)
    data['providers'] = providers
    save(data)


def remove_provider(name: str):
    """Remove o provedor e **todas** as credenciais dele no keyring.

    Apagar só a chave deixava o cookie de sessão (`cookie::<nome>`) órfão: o
    provedor sumia da tela e a credencial continuava guardada.
    """
    _delete_key(name)
    _delete_key(_cookie_key(name))
    data = load()
    data['providers'] = [p for p in data.get('providers', []) if p['name'] != name]
    save(data)


def set_provider_test(name: str, result: dict) -> bool:
    """Persist a redacted, bounded result from the UI's connection test."""
    if not isinstance(result, dict):
        return False
    data = load()
    provider = next((p for p in data.get('providers', []) if p.get('name') == name), None)
    if provider is None:
        return False
    record = {
        'ok': bool(result.get('ok')),
        'tested_at': datetime.now(timezone.utc).isoformat(timespec='seconds'),
    }
    verification = str(result.get('verification') or '').strip()
    if verification:
        record['verification'] = verification[:40]
    count = result.get('models_count')
    if isinstance(count, int) and count >= 0:
        record['models_count'] = count
    message = str(result.get('message') or result.get('error') or '').strip()
    if message:
        record['message'] = message[:220]
    provider['last_test'] = record
    save(data)
    return True


def get_active_model() -> str:
    """Return the selected model value, falling back safely to the first model."""
    models = all_picker_models()
    if not models:
        return ''
    selected = load().get('active_model')
    if selected and any(model['value'] == selected for model in models):
        return selected
    return models[0]['value']


def set_active_model(value: str):
    if not any(model['value'] == value for model in all_picker_models()):
        raise ValueError('O modelo selecionado não existe nos provedores salvos.')
    data = load()
    data['active_model'] = value
    save(data)


def _claude_desktop_alias_map() -> dict:
    """Map Claude-compatible picker IDs to real upstream provider/model IDs.

    Claude Desktop filters its gateway picker for Claude-shaped model IDs.
    The visible label still names the actual upstream model/provider; proxy
    requests are translated back through this map.
    """
    models = all_picker_models()
    active = get_active_model()
    models.sort(key=lambda model: (model['value'] != active, model['value'].casefold()))
    aliases = {}
    for index, model in enumerate(models, start=1):
        alias = 'claude-sonnet-5' if index == 1 else f'claude-sonnet-5-{index}'
        aliases[alias] = model['value']
    # Claude Desktop can retain the previously selected gateway model across
    # profile changes. Keep the known Invision preset ID routable during
    # migration, but do not advertise it as an extra picker option.
    if active:
        aliases['claude-opus-5-5'] = active
    return aliases


def claude_desktop_models() -> list:
    """Return Claude Desktop gateway model objects with valid IDs and honest labels."""
    aliases = _claude_desktop_alias_map()
    labels = {model['value']: model['label'] for model in all_picker_models()}
    return [
        {'name': alias, 'labelOverride': f"{labels[upstream]} (AI Bridge)"}
        for alias, upstream in aliases.items()
        if alias != 'claude-opus-5-5'
    ]


def claude_code_models() -> list:
    """Build the documented Claude Code modelPicker options format."""
    result = []
    for model in all_picker_models():
        option = {'model': model['value'], 'label': model['label']}
        if 'claude' not in model['value'].lower():
            option['behavesAs'] = 'claude-sonnet-5'
        result.append(option)
    return result


def get_provider_for_model(model: str) -> Optional[dict]:
    model = _claude_desktop_alias_map().get(model, model)
    for provider in get_providers():
        for configured_model in provider.get('models', []):
            label = configured_model.get('label', configured_model['id'])
            if model in (
                f"{provider['name']}/{configured_model['id']}",
                configured_model['id'],
                f"{label} · {provider['name']}",
            ):
                return provider
    return None


def get_model_id(model: str) -> Optional[str]:
    """Return the actual upstream model ID for any supported client model ID."""
    model = _claude_desktop_alias_map().get(model, model)
    for provider in get_providers():
        for configured_model in provider.get('models', []):
            label = configured_model.get('label', configured_model['id'])
            if model in (
                f"{provider['name']}/{configured_model['id']}",
                configured_model['id'],
                f"{label} · {provider['name']}",
            ):
                return configured_model['id']
    return None


def all_picker_models() -> list:
    result = []
    seen = set()
    for p in get_providers():
        for m in p.get('models', []):
            model_id = str(m.get('id', '')).strip()
            key = (p['name'], model_id)
            if not model_id or key in seen:
                continue
            seen.add(key)
            result.append({
                'value': f"{p['name']}/{model_id}",
                'label': f"{m.get('label', model_id)} · {p['name']}",
            })
    return result
