# ADR-0003 — Plugin do Claude Code (R3)

- **Data:** 2026-12-01
- **Estado:** aceita (fatia 1)
- **Fase:** R3 de `PRODUCT_COMPLETION.md`
- **Contexto:** o produto precisa de paridade funcional com
  [`openai/codex-plugin-cc`](https://github.com/openai/codex-plugin-cc) **sem** virar um
  plugin de host: o app desktop e o gateway continuam sendo o núcleo. O plugin é
  integração **opcional**, processo separado.

## Decisão

1. **Plugin gerado, não escrito à mão.** `ai_bridge/claude_plugin.py` produz a estrutura
   oficial — `.claude-plugin/plugin.json`, `commands/*.md`, `.mcp.json` e, quando pedido,
   `hooks/hooks.json` — a partir de uma tabela de comandos. Uma fonte de verdade, N
   arquivos derivados.
2. **Comando é wrapper fino.** Cada `.md` chama `ai-bridge <verbo>` e devolve a saída.
   Nenhum arquivo contém lógica de consenso, revisão, fila ou supervisor: o teste
   `test_commands_do_not_reimplement_orchestration` falha se alguém colar orquestração
   dentro do plugin.
3. **Onze verbos** com paridade ao `codex-plugin-cc`: `setup`, `doctor`, `status`,
   `result`, `cancel`, `delegate`, `review`, `adversarial-review`, `consensus`, `rescue`,
   `transfer`.
4. **MCP embutido**: `.mcp.json` aponta `ai-bridge mcp serve`, então o host também
   alcança as ferramentas `bridge_*` sem instalar nada além do app.
5. **Hooks são opt-in** (`--hooks`). O `Stop` chama `ai-bridge gate check --stop-hook`,
   que nunca falha o host (`|| true`): integração não pode quebrar a sessão do usuário.
6. **Review gate com limites duros**: `max_iterations`, `timeout_seconds`,
   `budget_tokens`; para com motivo explícito (`max_iterations`/`timeout`/`budget`/`clean`)
   e sempre reporta `interruptible: true`. Sem limite configurado, não é gate.
7. **Instalação reversível e conservadora**: instala em `~/.claude/plugins/ai-bridge`
   (ou `--out`); recusa sobrescrever pasta que não tenha o manifesto do AI Bridge sem
   `--force`; `uninstall` só remove o que prova ser nosso (nome no manifesto).

## Alternativas descartadas

| Alternativa | Por que não |
|---|---|
| Escrever o plugin em outro repositório e copiar | Divergência garantida entre núcleo e plugin; o teste de "sem orquestração duplicada" deixa de valer |
| Plugin com lógica própria chamando as CLIs diretamente | Duplica consenso/revisão, contra a instrução explícita |
| Hooks ligados por padrão | Hook que falha quebra a sessão do usuário; precisa ser escolha |
| Gate sem orçamento | "Revisão até limpar" nunca termina em repositório grande |
| Instalar apagando a pasta existente | Pode destruir plugin de terceiro do usuário |

## Consequências

- O usuário instala com `ai-bridge plugin install` (ou `build` para inspecionar antes) e
  reinicia o Claude Code.
- `delegate` e `rescue` continuam dependendo da política de execução (R1/UX1): o plugin
  não afrouxa o gate, ele só envia o pedido.
- Review gate não roda sozinho: é o host que chama, e só quando o hook foi instalado.

## Verificação

`tests/test_claude_plugin.py` (10): estrutura oficial, 11 comandos, ausência de
orquestração copiada, `.mcp.json`, hooks opt-in, recusa de sobrescrita alheia,
instalação/remoção idempotentes, recusa de remover plugin de terceiro, cada limite do
gate e leitura de limites do arquivo.

## Pendente nesta fase

Homologação **dentro** do Claude Code (slash command executando pelo host) exige a CLI
instalada no PATH do host e uma sessão real: fica `NOT_RUN` até execução comprovada. Não
declaro o R3 concluído por ter gerado arquivos.


## Correções após a validação do próprio host (2026-12-01)

O host tem um validador offline (`claude plugin validate <path>`). Rodado no plugin
gerado, ele **reprovou** — dois defeitos reais que os testes locais não pegariam:

1. **Frontmatter YAML inválido.** Descrições com dois-pontos (`Saúde do AI Bridge: proxy,
   política…`) quebravam o parser: o host avisava que o comando carregaria "com metadados
   vazios". Passou a ser gerado por `yaml.safe_dump`, que cita o valor.
2. **Ícone ausente.** O validador emite `ICON_MISSING`; o build agora gera
   `.claude-plugin/icon.png` (512×512, PNG, < 2 MB).

Lição registrada: `claude --plugin-dir X --help` **não** carrega plugin (controle negativo
com plugin quebrado saiu exit 0) — validar por `plugin validate`, não por `--help`.

Depois das correções: `Validation passed` e `These checks found nothing to report`.
O que continua sem prova é a **execução** de um comando dentro de uma sessão real.


## Hooks validados pelo host — e um defeito que eles revelaram (2026-12-01)

`claude plugin validate` foi rodado também na variante com `--hooks`: **Validation passed**,
e o validador lista os hooks que leu (`SessionStart`, `Stop`).

Rodar os comandos dos hooks de verdade revelou um defeito: `ai-bridge doctor --quiet` **não
existia** (argparse recusava com `unrecognized arguments`). O `|| true` do hook mascarava a
falha, então o `SessionStart` nunca diagnosticava nada — hook que parece funcionar e não faz.

Correção: `doctor` ganhou `--quiet` (silencioso, mantendo o código de saída), que serve
também para cron e automação. Depois disso, `doctor --quiet` sai 0 sem imprimir e
`gate check --stop-hook` sai 0, ambos exercitados de verdade.

Lição registrada: validar o arquivo de hook não basta — o **comando** dentro dele precisa ser
executado, senão o mascaramento (`|| true`) esconde um hook inerte.


## Todo comando do plugin resolve na CLI — e o `delegate` não resolvia (2026-12-01)

Validei o plugin pelo host, validei os hooks, e faltava o principal: **o verbo que cada
comando chama existe?**

`delegate` apontava para `ai-bridge jobs submit`, e esse subcomando **não existia**
(`invalid choice: 'submit'`). Um clique em `/ai-bridge:delegate` dentro do host falharia.

Correções:

1. `ai-bridge jobs submit --agent --mode --prompt [--workspace] [--approve]` passou a
   existir, indo pela única porta de execução (`runtime.submit`), sujeito à política. Sem
   `--approve` o resultado é bloqueado com motivo e **exit 4** — o plugin não aprova nada.
2. Teste de regressão que percorre `COMMANDS` e roda `ai-bridge <caminho> --help` para cada
   um: se alguém renomear um subcomando, o teste aponta o comando do plugin que quebrou.

Lição: validar estrutura e hooks não cobre o elo entre o plugin e o núcleo. O elo se prova
executando o verbo (aqui, via `--help`, sem custo e sem efeito colateral).
