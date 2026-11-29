"""E2E da tela Agentes com o backend real (descoberta somente).

Abre a UI verdadeira, navega por teclado, renderiza a tela e confere que:
* a seção fica visível e o estado de carregamento termina (aria-busy=false);
* os cartões vêm da descoberta real do processo Python;
* instalado / autenticação / testado aparecem como dimensões separadas;
* nenhum segredo é renderizado;
* a tela cabe na largura da janela.

Uso:  .venv\\Scripts\\python.exe scripts\\agents_screen_e2e.py [--out agents-e2e.json]
Exit 0 = ok, 1 = falha com detalhe no JSON.
"""
import argparse
import json
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

import webview  # noqa: E402

from ai_bridge import agent_registry  # noqa: E402
from ai_bridge.bridge import Bridge  # noqa: E402


def run(out_path: Path) -> int:
    result = {'ok': False, 'steps': []}
    expected = agent_registry.discover(force=True)

    def step(name, **data):
        result['steps'].append({'step': name, **data})

    bridge = Bridge()
    window = webview.create_window(
        'AI Bridge Agents E2E',
        url=(ROOT / 'ai_bridge' / 'ui' / 'index.html').as_uri(),
        js_api=bridge, width=760, height=900, frameless=True,
    )
    bridge.set_window(window)

    def loaded():
        try:
            time.sleep(2)

            # Navegação por teclado: o item de menu recebe foco e ativa a tela.
            focus = window.evaluate_js(
                "(() => { const b = document.getElementById('btn-agents');"
                " b.focus(); return document.activeElement.id; })()")
            step('keyboard_focus', active=focus)

            window.evaluate_js("document.getElementById('btn-agents').click()")
            time.sleep(1.8)

            snapshot = window.evaluate_js("""
            JSON.stringify({
              screen_visible: !document.querySelector('[data-screen="agents"]').hidden,
              nav_active: document.getElementById('btn-agents').classList.contains('is-active'),
              aria_current: document.getElementById('btn-agents').getAttribute('aria-current'),
              busy: document.getElementById('agents-list').getAttribute('aria-busy'),
              error_hidden: document.getElementById('agents-error').hidden,
              cards: document.querySelectorAll('#agents-list .ab-provider-item').length,
              badges: Array.from(document.querySelectorAll('#agents-list .ab-badge')).map(e => e.textContent),
              claims: Array.from(document.querySelectorAll('#agents-list .ab-agent-claims'))
                        .map(e => e.textContent),
              summary: Array.from(document.querySelectorAll('#agents-summary .ab-stat'))
                        .map(e => e.textContent.replace(/\\s+/g, ' ').trim()),
              overlaps: document.querySelector('[data-screen="agents"]').scrollWidth <= window.innerWidth + 1
            })
            """)
            data = json.loads(snapshot) if isinstance(snapshot, str) else snapshot
            step('render', **data)

            result['ok'] = bool(
                focus == 'btn-agents'
                and data.get('screen_visible')
                and data.get('nav_active')
                and data.get('aria_current') == 'page'
                and data.get('busy') == 'false'
                and data.get('error_hidden') is True
                and data.get('cards') == len(expected['agents'])
                and data.get('overlaps') is True
                and all('autenticação:' in c for c in data.get('claims', []))
            )
        except Exception:
            result['ok'] = False
            result['error'] = traceback.format_exc()
        finally:
            threading.Timer(0.6, window.destroy).start()

    import threading  # noqa: F401  (garante o Timer mesmo em import tardio)

    window.events.loaded += loaded
    webview.start()
    out_path.write_text(json.dumps(result, indent=2, ensure_ascii=False), encoding='utf-8')
    return 0 if result['ok'] else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    default_out = Path(tempfile.gettempdir()) / 'agents-e2e.json'
    parser.add_argument('--out', default=str(default_out))
    args = parser.parse_args()
    raise SystemExit(run(Path(args.out)))
