# Contribuindo com o AI Bridge

Obrigado pelo interesse. Este documento descreve o mínimo para uma contribuição
ser aceita sem retrabalho.

## Antes de abrir um PR

1. Rode a suíte inteira: `python -m pytest tests -q` (deve ficar verde).
2. Rode o lint: `ruff check --select E4,E7,E9,F ai_bridge/ tests/`.
3. Se mexeu na interface, valide contraste e teclado (ver `docs/engineering/TROUBLESHOOTING.md`).
4. Descreva no PR: problema, causa raiz, arquivos, correção, impacto, resultado
   dos testes e riscos. PR sem evidência de execução é pedido de mudança, não
   entrega.

## Ambiente

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt pytest ruff
```

Se `pip install` travar ou `pytest` criar pastas na raiz do repositório, siga
`docs/engineering/TROUBLESHOOTING.md` (self-check do pip e escritas em `%TEMP%`).

## Regras do projeto

- **Preservar o que existe.** Evolução, não reescrita: proxy, catálogo,
  integrações e configuração do usuário não podem quebrar.
- **Nenhum menu decorativo.** Tela nova exige backend, tratamento de erro e teste.
- **Nada de segredo no repositório.** Chaves vivem no keyring ou em variável de
  ambiente; tokens nunca em arquivo, log, screenshot ou teste.
- **`instalado` ≠ `autenticado` ≠ `conectado` ≠ `testado`.** A UI não pode
  colapsar esses estados.
- **Sem `shell=True`** e sem executar wrapper de shell de terceiros.
- **Testes não são reduzidos para passar.** Falha deve ser corrigida na causa.

## Estilo

- Português nos textos de UI e mensagens de erro; inglês em identificadores.
- Comentário só quando explica **por que**, não o que o código já diz.
- Uma mudança por commit, com mensagem no imperativo (`fix(proxy): ...`).

## Onde mexer

| Área | Arquivo | Cuidado |
|---|---|---|
| Rotas e streaming | `ai_bridge/proxy.py` | passthrough SSE não pode ser retraduzido |
| Credenciais | `ai_bridge/oauth.py`, `config.py` | nunca logar token; keyring é a fonte |
| Tradução de protocolo | `translate.py`, `responses_api.py` | tool_calls e stop_reason têm teste |
| Interface | `ai_bridge/ui/*` | escapar todo dado vindo do backend |
| Agentes | `agent_registry.py`, `agents.py`, `agent_jobs.py` | execução exige gate e consentimento |

## Licença

Ao contribuir você concorda em licenciar sua contribuição sob a licença MIT do
projeto (ver `LICENSE`).
