# BASELINE — ambiente e estado de partida

Registro do estado medido antes de qualquer alteração deste ciclo (UX0).
Nada aqui é estimativa: cada linha tem o comando que a produziu.

## Ambiente

| Item | Valor medido | Como |
|---|---|---|
| OS | Windows (win32) | `sys.platform` |
| Python | 3.12.10 | `python --version` |
| pytest | 9.2.0 (global) | `python -m pytest --version` |
| Node | v26.13.1 | `node --version` |
| git | 2.56.0.windows.4 | `git --version` |
| gh | 2.105.0, conta `LMPrado-DZ23` | `gh auth status` |
| .NET Framework | 4.8.1 (Release 534296) | registro `NDP\v4\Full` |
| pywebview | 6.2.1 (no venv) | `pip list` |
| pythonnet | 3.2.1 (no venv) | `pip list` |

## Repositório

O material de partida era um ZIP sem histórico git (`Test-Path .git` → `False`).
A árvore foi comparada com o remoto antes de qualquer checkout:

- `git fetch origin` + `git reset --mixed origin/main` → **1 diferença**:
  `.github/workflows/build.yml` ausente no ZIP (`git status` → ` D`).
- Conclusão: nenhum trabalho local seria perdido. O arquivo foi restaurado
  (`git checkout -- .github/workflows/build.yml`) e a árvore ficou limpa.
- Checkout da branch do PR: `git checkout -B feat/agent-orchestration origin/feat/agent-orchestration`
  → HEAD `d340341`, 5 arquivos, +167 linhas (agents.py, agent_jobs.py, docs/AGENTS.md, 2 testes).

## Baseline de testes

| Passo | Comando | Resultado |
|---|---|---|
| main (ZIP, sem git) | `python -m pytest tests -q` com `PYTHONPATH=.venv\Lib\site-packages` | **227 passed** em 10,34 s |
| branch `feat/agent-orchestration` (`d340341`) | idem | **235 passed** em 9,39 s |
| após UX0 | idem | **263 passed** em 9,98 s |

Das 235 → 263, **28 testes são novos** (13 contrato do registry, 14 UI/contrato da tela, 1 do probe).
Nenhum teste existente foi alterado, removido ou enfraquecido: `git diff --stat` mostra apenas
adições nos arquivos de teste.

## Falhas pré-existentes

Nenhuma. A suíte estava verde em `main` e na branch antes das mudanças.

## Nota de reprodução (ambiente desta máquina)

Duas armadilhas que **não** são defeito do projeto e não devem ser confundidas com regressão:

1. `pip install -r requirements.txt` travava no self-check de versão do pip.
   Funciona com `PIP_DISABLE_PIP_VERSION_CHECK=1` e execução sem `--upgrade pip`.
2. `pytest` não instalou no venv; a execução usou o `pytest` global com
   `PYTHONPATH` apontando para `.venv\Lib\site-packages`. Python 3.12.10 nas duas pontas.

## Bloqueio de ambiente registrado

`python -m webview`/`pywebview` **não inicializa nesta máquina**:

```
RuntimeError: Failed to resolve Python.Runtime.Loader.Initialize from
...\.venv\Lib\site-packages\pythonnet\runtime\Python.Runtime.dll
```

`dotnet` não existe no PATH e `PYTHONNET_RUNTIME=coreclr` falha
("Failed to create a .NET runtime (coreclr)"). Portanto `entry.py` e os scripts
E2E que abrem janela (`scripts/ui_form_e2e.py`, `scripts/desktop_smoke.py`,
`scripts/agents_screen_e2e.py`) estão **BLOCKED_BY_EXTERNAL** neste ambiente.
A tela foi validada em DOM real (Chromium/Playwright) com o payload verdadeiro do
backend — ver `PROGRESS.md`.

## Artefato empacotado (verificado em 2026-11-29)

| Item | Valor |
|---|---|
| arquivo | `dist/AI-Bridge.exe` (one-file) |
| tamanho | 35,2 MB |
| SHA-256 | `5A23AF27BC0F1AA39A40AA8F292458B1939DFAC37DE0557233CE2929B2BE597F` |
| módulos `ai_bridge.*` no PYZ | 37 |
| presentes | `runtime`, `execution_policy`, `supervisor`, `adapters.*`, `agent_jobs`, `agent_registry`, `context_exchange`, `review`, `consensus`, `workflow`, `workspaces`, `mcp_server` |
| ausentes por desenho | `ai_bridge.cli` (roda do pacote), `ai_bridge.mcp_server` (extra opcional), `ai_bridge.agents` (runner legado, removido do caminho) |

O tamanho anterior (24,3 MB) foi medido em outra fotografia do venv; a comparação
de PYZ entre os dois builds mostra como única diferença de módulos a saída de
`ai_bridge.agents`, sem novas dependências de terceiros (`pydantic`, `uvicorn`,
`mcp` e `psutil` estão fora do bundle).

## Empacotamento verificado por instalação (2026-11-29)

O wheel `dz23aibridge-1.0.0-py3-none-any.whl` foi instalado num venv limpo
(`uv pip install`) e usado a partir de um diretório neutro:

| Checagem | Resultado |
|---|---|
| `ai-bridge doctor --json` | exit 0, 6 agentes, `execution_enabled: false` |
| `ai-bridge agents list` | 6 linhas, exit 0 |
| `ai-bridge jobs prune --dry-run --json` | exit 0 |
| import de `adapters`, `runtime`, `supervisor`, `execution_policy`, `mcp_server` | ok |
| `ai_bridge/ui/` no site-packages | `index.html`, `app.js`, `app.css`, `assets/`, `icons/` |

Isso é o que o job `package` do CI passou a exigir em todo push.

### O `.exe` é GUI, não CLI

`build.spec` usa `console=False`. Um despacho de CLI dentro deste binário foi
tentado e **descartado**: sem console, `sys.stdout` não é confiável e o processo
travou (`exit=-1`, 0 bytes em stdout/stderr) ao rodar `AI-Bridge.exe doctor --json`.

Decisão: o executável é a interface gráfica; a CLI é o console script do pacote
(`pip install dz23aibridge` → `ai-bridge ...`). Documentado em `docs/RELEASE.md`.

## Artefatos empacotados (verificado em 2026-11-30)

| Artefato | Tamanho | SHA-256 | Console |
|---|---|---|---|
| `dist/AI-Bridge.exe` | 35,2 MB | `5A23AF27BC0F1AA39A40AA8F292458B1939DFAC37DE0557233CE2929B2BE597F` | não (GUI) |
| `dist/ai-bridge-cli.exe` | 26,1 MB | `92DA4C61790BF3BE774CE42F2686595E4AF0E8C3721F895A9E83BB461096E4D1` | sim |

Smoke test do binário de CLI nesta máquina (com `TEMP` apontando para diretório
gravável, porque `%TEMP%` do usuário é bloqueado aqui):

| Comando | Resultado |
|---|---|
| `ai-bridge-cli.exe doctor --json` | exit 0, agentes listados |
| `ai-bridge-cli.exe workflow validate <válido> --json` | exit 0 |
| `ai-bridge-cli.exe workflow validate <inválido> --json` | exit 1, erro de chave `command` |
| `ai-bridge-cli.exe jobs list --json` | exit 0 |
| `ai-bridge-cli.exe --help` | exit 0, 22 linhas |

## Wheel inspecionado (2026-11-30)

| Verificação | Resultado |
|---|---|
| Módulos `.py` no wheel vs fonte | **39/39**, sem sobra |
| Arquivos da UI no wheel | **12** (`index.html`, `app.js`, `app.css`, `assets/*`) |
| `entry_points.txt` | presente (`ai-bridge = ai_bridge.cli:main`) |
| Import de **todos** os módulos em venv limpo (só o wheel) | **37/37** ok |
| `ai-bridge doctor --json` no venv limpo | exit 0 |
| `ai-bridge agents list --json` | exit 0 |
| `ai-bridge jobs list --json` | exit 0 |
| `ai-bridge review check …` | exit 0 |
| `ai-bridge mcp serve` **sem** o extra `[mcp]` | exit **4** + `pip install "dz23aibridge[mcp]"`, sem traceback |

O wheel é auto-suficiente para a CLI; a GUI depende de `pywebview` e o MCP do
extra opcional, ambos com degradação explícita.
