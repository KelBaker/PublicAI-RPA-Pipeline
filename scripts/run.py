"""Executa o pipeline de coleta e enriquecimento pela linha de comando,
sem precisar subir o servidor da API.

Uso:
    python scripts/run.py --dias 3 --modalidade 8
    python scripts/run.py --dias 1 --max-paginas 5   # limita a coleta, útil para testar rápido
"""
import argparse
import sys
from pathlib import Path

# Garante UTF-8 no stdout: evita mojibake/erro ao logar caracteres acentuados
# em consoles Windows configurados com codepage cp1252.
if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.services.orchestrator import executar_pipeline  # noqa: E402


def main() -> None:
    parser = argparse.ArgumentParser(description="Classificador de Licitações Públicas")
    parser.add_argument("--dias", type=int, default=1, help="Quantos dias para trás buscar contratações")
    parser.add_argument("--modalidade", type=int, default=8, help="Código da modalidade de contratação no PNCP")
    parser.add_argument(
        "--max-paginas",
        type=int,
        default=None,
        help="Limita quantas páginas da API coletar (padrão: sem limite, coleta tudo do período)",
    )
    args = parser.parse_args()

    if args.dias < 1:
        parser.error("--dias deve ser >= 1")
    if args.max_paginas is not None and args.max_paginas < 1:
        parser.error("--max-paginas deve ser >= 1 (omita para não ter limite)")

    resultado = executar_pipeline(
        dias=args.dias,
        codigo_modalidade=args.modalidade,
        max_paginas=args.max_paginas,
    )
    print(resultado)


if __name__ == "__main__":
    main()
