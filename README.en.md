# AI Bridge

> A local proxy for Claude Code, Claude Desktop and Codex Desktop, with compatible providers,
> model diagnostics, and fail-closed agent execution.

[![CI](https://github.com/LMPrado-DZ23/ai-bridge/actions/workflows/ci.yml/badge.svg)](https://github.com/LMPrado-DZ23/ai-bridge/actions/workflows/ci.yml)
[![Build](https://github.com/LMPrado-DZ23/ai-bridge/actions/workflows/build.yml/badge.svg)](https://github.com/LMPrado-DZ23/ai-bridge/actions/workflows/build.yml)

🇧🇷 Portuguese documentation: [README.md](README.md)

## Current state — 2026-12-13, current branch tip (`git rev-parse HEAD`)

| What | State |
|---|---|
| **Published** in the `latest` release | build from **2026-11-06**, before cycle C: no Reviews/Workflows/MCP screens, no `handoff`/`review`/`consensus`/`workflow`/`workspaces`, no CLI binary |
| **This branch** (`codex/bridge-goal-continuity-v4`) | pushed homologation branch; PR [#3](https://github.com/LMPrado-DZ23/ai-bridge/pull/3) is open, not merged to `main` |
| PyPI | **nothing published** (`dz23aibridge` returns 404) |
| NSIS installer | current candidate built and installed/uninstalled locally; clean external machine, signing and SmartScreen remain unverified |

The public `latest` release remains the older build; this branch's installer is attached to the local candidate report and is not a published release.

The cover screenshot in the Portuguese README is a current operator-provided capture from
2026-12-12; it shows that environment's 11 providers and 139 models, not a fixed project-wide
catalog. The historical screenshots and hashes are listed in [docs/SCREENSHOTS.md](docs/SCREENSHOTS.md).
The current local smoke proves the native window lifecycle, but live client/provider
inference is still not claimed. CI for the current branch tip must be confirmed by
matching `headSha` in the push and pull-request workflows; the PR is open and has not
been merged.

The current native executable capture is in
[docs/images/native-window-2026-12-13.png](docs/images/native-window-2026-12-13.png).
It was captured from `dist/AI-Bridge/AI-Bridge.exe` with an isolated empty profile and
proves the packaged window renders; it is not evidence of live provider inference.

### Two binaries, one for each use

| Binary | Console | Use |
|---|---|---|
| `AI-Bridge.exe` | no (GUI) | desktop app |
| `ai-bridge-cli.exe` | yes | CLI, scripts, CI |

Running the CLI from the GUI binary **does not work**: a windowed process has no
reliable `stdout` (measured: `doctor --json` hung with exit -1 and zero bytes).

## Provider from an existing login (no API key)

If you already signed in with `codex` or `claude`, the home screen offers
"use a login that already exists". The provider is created with the models the CLI
itself knows (Codex: 12 slugs from `models_cache.json`; Claude: read from the
installed binary), and the credential comes from that login.

Each provider also shows its credential state (valid/expired/missing), expiry and the
exact request URL — on screen and via `ai-bridge providers check` — without any
inference call.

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
- **Agents screen**: lists Codex, Claude Code, Cursor, Copilot, Gemini and
  OpenCode with path, version, and the reason when they cannot be used. The
  installed CLI's real `--help` is read; flags are never invented.
- **Tasks screen**: persistent queue with per-task state, cancellation and an
  execution **preview** (argv, cwd, limits, prompt over stdin). Execution is
  **off by default**: it requires a policy file created by the human
  (`ai_bridge.policy/v1`) plus explicit approval per request.
- **CLI**: `ai-bridge doctor`, `agents list`, `jobs list/status/result/cancel/prune`
  and `mcp serve`, with JSON output and fixed exit codes (0/1/2/3/4).
- **MCP server (optional)**: stdio, official SDK, eight `bridge_*` tools,
  read-only by default; install with `pip install "dz23aibridge[mcp]"`.
- **Offline test suite**, with no network and no real credentials in the test contract.

## Provider fallback (opt-in)

By default the proxy tries **one** provider. To allow fallback on transient
failures (5xx/429/timeout), add to `config.json`:

```json
{ "routing": { "allow_fallback": true, "max_attempts": 2 } }
```

Authentication/request errors (4xx) **never** switch destinations; only transient
failures try the next provider, and candidates without credentials are skipped.
Streaming has no fallback.

## Command line

```bash
ai-bridge doctor                  # environment, versions, discovered agents
ai-bridge agents list --json      # discovery only, never executes
ai-bridge jobs list --json        # persistent task queue
ai-bridge jobs cancel <id>        # request cancellation
ai-bridge jobs prune --older-than 30 --dry-run
ai-bridge mcp serve               # stdio MCP server (stdout is protocol only)
ai-bridge handoff export --objective "review X" --out h.json   # redacted handoff
ai-bridge handoff validate h.json
ai-bridge review check findings.json --workspace . --fail-on high   # dedupe + line check
ai-bridge consensus check opinions.json --markdown   # divergence and confidence
ai-bridge workflow validate workflow.json --markdown   # DAG waves, never executes
ai-bridge workspaces add . --label "Project"   # authorize a directory
```

## Execution is opt-in

Nothing runs until a human creates an execution policy and approves each task:

```json
{
  "schema": "ai_bridge.policy/v1",
  "enabled": true,
  "agents": ["codex"],
  "workspace_roots": ["/path/to/project"],
  "max_timeout_seconds": 600,
  "max_output_bytes": 200000,
  "max_concurrent": 1,
  "max_queue": 50,
  "expires_at": "2026-12-31"
}
```

Point `AI_BRIDGE_POLICY_FILE` at it (or place it at
`~/.ai-bridge/execution-policy.json`). See
[docs/engineering/EXECUTION_POLICY.md](docs/engineering/EXECUTION_POLICY.md).

## Install (Windows)

Download the latest installer or portable binary from the
[releases page](https://github.com/LMPrado-DZ23/ai-bridge/releases/latest).
Requires WebView2 (present on Windows 10/11).

The public `latest` binaries predate this branch. Live provider inference, full agent execution,
clean external Windows installation, signing/SmartScreen, and native Linux/macOS windows are
not claimed as homologated here. See the Portuguese compatibility and homologation documents
for the measured limits; this branch is documentation-ready, not release-ready.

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
- [docs/SCREENSHOTS.md](docs/SCREENSHOTS.md) — image provenance and hashes.
- [docs/README-V4-AUDIT.md](docs/README-V4-AUDIT.md) — claim ledger and editorial audit.
- [docs/METADATA-SUGGESTIONS.md](docs/METADATA-SUGGESTIONS.md) — metadata proposals not applied to GitHub.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Changes use short imperative commits and
must keep the suite green.

## License

MIT — see [LICENSE](LICENSE).

