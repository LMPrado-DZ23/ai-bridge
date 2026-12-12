# Matriz de compatibilidade

O inventário auditável está em [`compatibility.csv`](../compatibility.csv). Cada linha
usa exclusivamente `VERIFIED_LIVE`, `VERIFIED_CONTRACT`, `UNSUPPORTED`, `BLOCKED` ou
`NOT_TESTED`; ausência de credencial não é apresentada como conexão válida.

Regra: **capacidade só é anunciada depois de verificada**. A matriz vive em
`ai_bridge/compat.py` e é coberta por `tests/test_compat.py`.

| Provedor | Chat | Responses | Streaming | Tools | Imagens | Verificado |
|---|---|---|---|---|---|---|
| OpenAI | ✅ | ✅ | ✅ | ✅ | ✅ | chat, streaming, tools |
| DeepSeek | ✅ | ✅ | ✅ | ✅ | — | chat, responses, streaming |
| Anthropic (API) | — | — | ✅ | ✅ | ✅ | streaming, tools |
| Gemini | ✅ | — | ✅ | ✅ | ✅ | chat, streaming |
| Groq | ✅ | — | ✅ | ✅ | — | chat, streaming |
| Mistral | ✅ | — | ✅ | ✅ | — | chat |
| OpenRouter | ✅ | — | ✅ | ✅ | ✅ | chat, streaming |
| Ollama | ✅ | — | ✅ | — | ✅ | chat, streaming |
| Codex (OAuth) | — | ✅ | ✅ | ✅ | ✅ | responses, streaming |
| Claude (OAuth) | — | ✅ | ✅ | ✅ | ✅ | responses, streaming |

Legenda da tabela histórica: ✅ declarado · — não suportado/desconhecido. Para o estado
de release, prevalece o CSV: `VERIFIED_CONTRACT` comprova somente o contrato isolado e
`VERIFIED_LIVE` exige uma requisição real autorizada.

## Como validar uma capacidade

1. `chat`: `POST /v1/chat/completions` com mensagem curta e conferir `choices[0]`.
2. `responses`: `POST /v1/responses` com `store=false`, `stream=true`, `input` em lista.
3. `streaming`: conferir eventos SSE (`data:`/`response.output_text.delta`) sem buffer.
4. `tools`: enviar uma `function_call` e verificar o `tool_calls`/`function_call` de volta.
5. `images`: apenas onde a API aceita `image_url`/parte de imagem.

Se o provedor não suportar, a UI e a documentação devem dizer **limitação**, nunca "conectado".

## Verificação live corrente

Em 2026-12-12, o diagnóstico do executável instalado repetiu a descoberta de
modelos sem enviar prompts: DeepSeek retornou 2 modelos, Groq retornou 11 e
Ollama Cloud retornou 27. Essas linhas agora aparecem como `VERIFIED_LIVE` apenas
para a capacidade de descoberta; nenhuma delas promove automaticamente chat,
streaming ou tool calling.

O adaptador Responses para provedores Chat Completions também foi corrigido em
2026-12-12: com `stream=true`, o bridge agora abre o stream upstream e traduz os
fragmentos de texto e chamadas de ferramenta enquanto chegam. A suíte local cobre
fragmentação, `[DONE]`, `finish_reason` e o evento terminal; isto valida o contrato
do adaptador, não uma chamada live a um provedor externo.

Em 2026-12-05, o botão de teste foi reproduzido pelo bridge com a credencial já
configurada localmente para DeepSeek, sem registrar ou exibir a chave:

```text
GET https://api.deepseek.com/v1/models → HTTP 200 → 2 modelos
POST https://api.deepseek.com/v1/chat/completions (deepseek-chat, max_tokens=1) → HTTP 200
POST .../chat/completions (stream=true) → HTTP 200 → eventos SSE delta/final
POST .../chat/completions (tool_choice=function) → HTTP 200 → tool call e argumentos
```

Essa evidência valida descoberta, inferência sintética, streaming SSE e tool calling
para o DeepSeek. Ela não promove automaticamente outras APIs ou clientes: cada
provedor/protocolo continua separado na matriz.

O fluxo de subagente do Codex CLI também foi executado em um workspace descartável,
com política temporária e aprovação explícita: `runtime.submit` enfileirou o job e o
supervisor terminou em `succeeded`, sem alteração de arquivos. Isso valida somente o
modo `delegate`; o MCP do ambiente real continua separado e bloqueado pela política
de workspace/contexto.
