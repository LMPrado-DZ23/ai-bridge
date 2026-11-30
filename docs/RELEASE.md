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

## O `.exe` não tem CLI

`AI-Bridge.exe` é uma aplicação **GUI** (`console=False` no `build.spec`): sem
console não há `stdout` confiável. O despacho de CLI nesse binário foi testado e
**descartado** — travava com `AI-Bridge.exe doctor --json` (exit -1, zero bytes).

A CLI vive no pacote instalável:

```powershell
pip install dz23aibridge
ai-bridge doctor --json
```

Se um dia for necessário CLI a partir de executável, o caminho é um **segundo
binário** com `console=True` (não o mesmo), e o instalador passa a distribuir os
dois.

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
