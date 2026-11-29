# AI Bridge

> A local proxy that connects Claude Code, Claude Desktop and Codex Desktop to
> **any AI provider** — via API key, environment variable, or OAuth reusing the
> session your CLI already stored.

[![CI](https://github.com/LMPrado-DZ23/ai-bridge/actions/workflows/ci.yml/badge.svg)](https://github.com/LMPrado-DZ23/ai-bridge/actions/workflows/ci.yml)
[![Build](https://github.com/LMPrado-DZ23/ai-bridge/actions/workflows/build.yml/badge.svg)](https://github.com/LMPrado-DZ23/ai-bridge/actions/workflows/build.yml)

🇧🇷 Portuguese documentation: [README.md](README.md)

## What it is

A desktop app (Python + pywebview) that runs an HTTP proxy on `127.0.0.1` and
speaks each client's protocol:

```
Claude Code / Claude Desktop ──(Anthropic Messages)──┐
Codex Desktop ───────────────(OpenAI Responses)──────┤──►  AI Bridge  ──►  Provider
Other clients ───────────────(OpenAI Chat)───────────┘    127.0.0.1
```

## Features

- **Three authentication modes per provider**: API key in the OS keyring,
  environment variable (`env_key`), or **OAuth** reusing the session written by
  `codex`, `claude`, `gemini`, `gcloud`, `hf`, `wrangler` and `gh`.
- **Automatic model discovery** (`GET /models`, Ollama `/api/tags`) with a
  free-only filter.
- **DeepSeek Harness import** from `~/.dsh/profiles/<profile>/cordis.patch.yml`.
- **Unified catalog for Codex Desktop** with reversible connect/disconnect.
- **Protocols**: Anthropic Messages, OpenAI Chat Completions and OpenAI
  Responses, with SSE passthrough when the upstream already speaks it.
- **Agents screen (discovery only)**: lists Codex, Claude Code, Cursor, Copilot,
  Gemini and OpenCode with path, version and the reason when they cannot be
  used. Task execution is **disabled** in this version.
- **350+ offline tests**, no network and no real credentials.

## Install (Windows)

Download the latest installer or portable binary from the
[releases page](https://github.com/LMPrado-DZ23/ai-bridge/releases/latest).
Requires WebView2 (present on Windows 10/11).

## Run from source (any OS with Python 3.10+)

```bash
python -m venv .venv
.venv\Scripts\pip install -r requirements.txt   # Windows
# source .venv/bin/activate && pip install -r requirements.txt   # macOS/Linux
.venv\Scripts\python entry.py
```

Run tests:

```bash
python -m pytest tests -q
```

If `pip` hangs or `pytest` writes temp folders into the repository, follow
[docs/engineering/TROUBLESHOOTING.md](docs/engineering/TROUBLESHOOTING.md).

## Package (PyPI)

The project also builds as the `dz23aibridge` distribution:

```bash
python -m build
python -m twine check dist/*
ai-bridge          # console script after pip install
```

Publishing uses PyPI Trusted Publishing (OIDC) through
`.github/workflows/release-please.yml` — no API token is stored anywhere.

## Destinations

| Destination | Protocol | How it connects |
|---|---|---|
| **Claude Code** | Anthropic | `ANTHROPIC_BASE_URL` in `~/.claude/settings.json` |
| **Claude Desktop** | 3P gateway | reversible profile in `%LOCALAPPDATA%\Claude-3p\configLibrary` |
| **Codex Desktop** | OpenAI Responses | local provider + unified JSON catalog, one-click toggle |

## Security

- Keys never reach `~/.ai-bridge/config.json`; they live in the keyring,
  an environment variable, or the CLI's own OAuth file.
- Proxy bound to `127.0.0.1` with `Host` validation.
- The UI receives state booleans only (`has_key`, `connected`), never secrets.
- Every URL opened in the browser goes through a scheme/host/path allowlist.
- Agent output is treated as untrusted data: it is escaped and never becomes
  markup.

Report vulnerabilities per [SECURITY.md](SECURITY.md).

## Documentation

- [docs/OAUTH.md](docs/OAUTH.md) — OAuth sources, refresh, PKCE, limitations.
- [docs/engineering/SECURITY_AUDIT.md](docs/engineering/SECURITY_AUDIT.md) — audit findings and status.
- [docs/engineering/ARCHITECTURE.md](docs/engineering/ARCHITECTURE.md) — frontend → bridge → service map.
- [docs/engineering/COMPATIBILITY_MATRIX.md](docs/engineering/COMPATIBILITY_MATRIX.md) — capability matrix per adapter.
- [docs/engineering/PROGRESS.md](docs/engineering/PROGRESS.md) — current checkpoint.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Changes use short imperative commits and
must keep the suite green.

## License

MIT — see [LICENSE](LICENSE).

