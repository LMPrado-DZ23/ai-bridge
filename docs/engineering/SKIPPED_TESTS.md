# Testes ignorados — inventário e procedimento

Atualizado em 2026-11-30. Nenhum teste foi removido nem critério reduzido para
deixar o CI verde: o que está aqui é **específico de plataforma** e roda em outro
ponto da matriz.

Comando para reproduzir com motivos:

```powershell
.\venv\Scripts\python.exe -m pytest tests -q -rs
```

## Windows local — 2 skips

| Arquivo | Teste | Motivo | Impacto | Pré-requisito | Procedimento |
|---|---|---|---|---|---|
| `tests/test_workspaces.py:239` | `test_store_directory_is_private` | permissão POSIX (0700) não existe no Windows; a ACL é outra | nenhum: no Windows o arquivo `workspaces.json` é protegido por ACL de perfil, não por bits | Linux ou macOS | roda no job `test (ubuntu-latest)` e `test (macos-latest)` |
| `tests/test_launchers.py:184` | teste de launcher específico de POSIX | `_launch_cli` só abre terminal no Windows; em POSIX o comportamento é recusar com mensagem | nenhum: o caminho POSIX é justamente "não configurado" | Linux ou macOS | roda no job `test (ubuntu-latest)` |

## Linux/macOS — 6 skips

Todos são `@pytest.mark.skipif(sys.platform != 'win32')`:

| Arquivo | Teste | Motivo |
|---|---|---|
| `tests/test_execution_policy.py:379` | comparação de caminho sem caixa | diferença de caixa só existe no Windows |
| `tests/test_f1_hardening.py:347` | fallback `taskkill` | `taskkill` é do Windows |
| `tests/test_launchers.py:140,150,160,171` | abertura de terminal com `cmd.exe` | `cmd.exe` é do Windows |

## O que mudou nesta fase

Havia 5 skips locais. Dois deles passaram a rodar **de fato** no Windows:

- `tests/test_workspaces.py` (resolução de symlink e duplicata por symlink) agora
  tenta `symlink_to` e, sem privilégio, cria uma **junction** (`mklink /J`), que não
  exige administrador.
- `tests/test_review.py` (escape por symlink de arquivo) exercita o mesmo guarda
  simulando o `Path.resolve()` para fora do workspace quando o link não é possível.

Resultado: 987 testes locais, **2 skips** (era 5), e a matriz cobre todos os
ignorados em alguma plataforma.
