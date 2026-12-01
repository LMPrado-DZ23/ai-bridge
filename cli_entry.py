"""Entrada do binário de linha de comando (console).

`AI-Bridge.exe` é GUI (`console=False`); este script gera um executável separado
com console, para que a CLI tenha `stdout`/`stderr` reais e código de saída.
"""
import sys

from ai_bridge.cli import main

if __name__ == '__main__':
    raise SystemExit(main(sys.argv[1:]))
