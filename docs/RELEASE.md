# Publicação — runbook

Como publicar o AI Bridge. **Nada aqui roda sozinho**: cada passo é uma decisão
humana. O CI publica via Trusted Publishing (OIDC), sem token no repositório.

## Pré-requisitos (uma vez)

1. **Trusted Publisher no PyPI** para o projeto `dz23aibridge`:
   - owner: `LMPrado-DZ23`, repositório: `ai-bridge`
   - workflow: `release-please.yml`, environment: `pypi`
2. **Environment `pypi`** no GitHub com a regra de proteção desejada.
3. O workflow `release-please.yml` precisa estar na **branch padrão** — o
   `workflow_dispatch` só existe lá. Hoje ele está em `feat/agent-orchestration`
   (por isso o dry-run retornou 404 até o merge).

## Verificação antes da tag (obrigatória)

```powershell
# 1. suíte verde
$env:TEMP=(Resolve-Path .tmpdir).Path; $env:TMP=$env:TEMP; $env:TMPDIR=$env:TEMP
.\.venv\Scripts\python.exe -m pytest tests -q

# 2. lint
.\.venv\Scripts\ruff.exe check --select E4,E7,E9,F ai_bridge/ tests/ scripts/ entry.py

# 3. wheel íntegro e instalável
.\.venv\Scripts\python.exe -m build --wheel --no-isolation --outdir dist .
.\.venv\Scripts\python.exe -m twine check dist/*.whl

# 4. instalar num venv limpo e usar
python -m venv .tmpdir\venv-check
uv pip install --python .tmpdir\venv-check\Scripts\python.exe dist\dz23aibridge-*.whl
cd .tmpdir; .\venv-check\Scripts\ai-bridge.exe doctor --json
```

Critério de sucesso: `doctor --json` com `"ok": true`, `execution_enabled: false`
e os agentes listados; `twine check` PASSED.

## Publicar

```powershell
git checkout main
git pull
git tag -a v1.0.0 -m "AI Bridge 1.0.0"
git push origin v1.0.0
```

O push da tag dispara `.github/workflows/release-please.yml`, que constrói o
sdist/wheel e publica no PyPI com OIDC.

**Ação irreversível**: versão publicada no PyPI não pode ser reutilizada nem
apagada. Confirme a versão em `ai_bridge/version.py` antes de taguear.

## Verificação depois

```powershell
gh run list --repo LMPrado-DZ23/ai-bridge --limit 3
python -m venv .tmpdir\venv-pypi
uv pip install --python .tmpdir\venv-pypi\Scripts\python.exe dz23aibridge==1.0.0
cd .tmpdir; .\venv-pypi\Scripts\ai-bridge.exe doctor --json
```

## Rollback

| Situação | Ação |
|---|---|
| tag criada, workflow falhou antes do upload | apagar a tag (`git tag -d`, `git push --delete origin v1.0.0`) e corrigir |
| pacote publicado com defeito | publicar `1.0.1` com a correção — **não** é possível reutilizar 1.0.0 |
| instalador com defeito | não é versionado no PyPI; republicar o artefato e o release do GitHub |

## Dois executáveis, um para cada uso

| Binário | Spec | Console | Uso |
|---|---|---|---|
| `AI-Bridge.exe` | `build.spec` | **não** (GUI) | aplicativo desktop |
| `ai-bridge-cli.exe` | `build_cli.spec` | **sim** | CLI, scripts e CI |

O despacho de CLI dentro do binário GUI foi tentado e **descartado**: sem console
o processo não tem `stdout` confiável (`doctor --json` travou com exit -1 e zero
bytes). Por isso a CLI tem binário próprio, com console de verdade.

```powershell
pyinstaller build.spec        # AI-Bridge.exe
pyinstaller build_cli.spec    # ai-bridge-cli.exe (26 MB)
```

Equivalente pelo pacote: `pip install dz23aibridge` → `ai-bridge doctor --json`.

**Nota de execução**: binários one-file extraem para `%TEMP%`. Em ambiente onde
o `%TEMP%` do usuário não é gravável, rode com `TEMP`/`TMP` apontando para um
diretório gravável (foi o caso desta máquina: `.tmpdir\exe-tmp`).

## O nome no PyPI está livre (verificado)

`https://pypi.org/pypi/dz23aibridge/json` → **404** em 2026-11-30: o projeto nunca
foi publicado. A primeira subida cria a versão; não existe release anterior para
"consertar" nem número já consumido.

## Instalador (separado do PyPI)

Requer NSIS 3 (`winget install NSIS.NSIS`):

```powershell
pyinstaller build.spec
python scripts/build_installer.py
```

Sem NSIS o script sai com código 4 e a instrução de instalação; nunca gera
artefato pela metade. Verificação manual depois de construir: instalar, abrir
pelo Menu Iniciar, conferir autostart opcional, desinstalar e confirmar que
`~/.ai-bridge` foi preservado.

## Recuperar configuração perdida ou migrar de máquina

```powershell
ai-bridge config path                       # onde fica o config.json
ai-bridge config export --out backup.json   # provedores, destinos e preferências
ai-bridge config import backup.json         # mescla; não sobrescreve sem --force
ai-bridge config import backup.json --force # sobrescreve provedor de mesmo nome
```

O export **não contém chaves**: elas vivem no keyring do sistema. Depois de importar,
recadastre as chaves que faltarem — o app mostra quais provedores estão sem credencial.

O import faz backup do `config.json` atual antes de gravar e ignora entradas sem
`name`/`base_url`. Exit codes: `0` ok · `1` JSON inválido · `3` arquivo ausente.

## Diagnóstico de provedor (sem gastar cota)

```powershell
ai-bridge providers check            # todos
ai-bridge providers check codex      # um
ai-bridge providers check --json     # para script
```

Mostra, por provedor: protocolo, situação da credencial (`válida`, `expirada
(renovação necessária)`, `ausente`, `chave no keyring`, `variável X`), quantidade de
modelos e a **URL exata** que o request usaria. Não chama a API de inferência — serve
para responder "por que meu request falha?" antes de qualquer tentativa real.

Exemplo nesta máquina (2026-11-30):

```
codex          responses  válida      modelos= 1  https://chatgpt.com/backend-api/codex/responses
claude         anthropic  válida      modelos= 1  https://api.anthropic.com/v1/messages
```

### Falha de gravação tem código próprio

`config import`/`config export` que não conseguem gravar (permissão, caminho
inexistente) devolvem **exit 4** com mensagem e o caminho do arquivo — antes saía um
traceback do Python. `4` é o mesmo código de "bloqueado por política", usado aqui para
"o ambiente não permitiu concluir".
