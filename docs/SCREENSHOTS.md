# Screenshot manifest

This manifest separates public image provenance from visual checks performed on the current
working tree. API keys, OAuth tokens and prompts are absent. Local usernames and filesystem
paths were redacted before publication.

## Versioned images

| File | Screen | Source SHA | Mode | Size | SHA-256 |
|---|---|---|---|---:|---|
| 01-home-destinos.png | Destinos | c309397 | real UI in Chromium | 1034x549 | 96f62da7a659f34126b03fe4b01a97987613fb996a659c98081b761bf7fe5312 |
| 02-agentes.png | Agentes | c309397 | real UI in Chromium; paths redacted | 1034x549 | 21da38ae0c68e70fcbce4777b3a394afad662e58399727060b4f0290367996eb |
| 03-tarefas-politica.png | Tarefas | c309397 | real UI in Chromium | 1034x549 | 39323de36c2563684c8f44cb2e1bc878c084ece0e16fef6c3d40f0f1087ca40c |
| 04-monitoramento.png | Monitoramento | c309397 | real UI in Chromium | 1034x549 | 2b92f74bcfc98407b89aae65d209ad02b776db2a442490a37cadc3f4b973806e |
| 05-provedores-diagnostico.png | Provedores | c309397 | real UI in Chromium | 1034x549 | 48be7fb94c812ddcb52d6ea370d6714f9e680696b253b81bbf3e535e3674145d |

## Current operator capture

| File | Screen | Date/source | Size | SHA-256 | Notes |
|---|---|---|---:|---|---|
| current-destinos-2026-12-12.png | Destinos | operator-provided capture, 2026-12-12 | 897x856 | 4f796ab3147b4aa18aaadaf89e251975d6e2a6deb3a729c94c241cdc15654228 | shows 11 providers, 139 models and Claude Code connected in that environment |

## Current native executable capture

| File | Screen | Date/source | Size | SHA-256 | Notes |
|---|---|---|---:|---|---|
| native-window-2026-12-13.png | Destinos in native window | `dist/AI-Bridge/AI-Bridge.exe`, isolated temporary profile, 2026-12-13 | 684x953 | d250ce4dee3b6fa8e06b2e003df290df56690f059cb5c950f036cb5182486a91 | proves the packaged native window renders; no credentials or live provider call |

The images are historical references, not proof that credentials or live inference worked.
The current HEAD was also visually opened in browser fallback on 2026-12-12 at 1280x900. The
operator capture is kept separately because it reflects local configuration and must not be
read as a universal provider/model count or live-inference proof.

## Reproduction

Start the current tree with 'python entry.py --browser', open the printed loopback URL, and
capture each screen at a fixed viewport after the backend finishes loading. Review the full
image and a reduced-size copy for secrets or PII before committing. Never use a real prompt,
token or private fixture to improve a screenshot.
