"""Executa a análise existente sobre dados exportados do Data Mart."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from analise.correlacao import _ler_totais_brutos_semanais, gerar_analise
from config import OUTPUTS_DIR


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Aplica a análise existente aos arquivos exportados do Data Mart."
    )
    parser.add_argument(
        "--posts",
        type=Path,
        default=OUTPUTS_DIR / "warehouse_export" / "posts_filtrados.json",
        help="JSON de posts exportado do DuckDB.",
    )
    parser.add_argument(
        "--articles",
        type=Path,
        default=OUTPUTS_DIR / "warehouse_export" / "artigos_filtrados.csv",
        help="CSV de artigos exportado do DuckDB.",
    )
    parser.add_argument("--top", type=int, default=30, help="Tamanho dos rankings.")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=OUTPUTS_DIR / "warehouse_analysis",
        help="Pasta para as tabelas de análise.",
    )
    args = parser.parse_args()

    if not args.posts.exists():
        raise FileNotFoundError(f"JSON de posts não encontrado: {args.posts}")
    if not args.articles.exists():
        raise FileNotFoundError(f"CSV de artigos não encontrado: {args.articles}")

    posts = pd.DataFrame(json.loads(args.posts.read_text(encoding="utf-8")))
    artigos = pd.read_csv(args.articles, low_memory=False)
    tabelas = gerar_analise(
        posts,
        artigos,
        max(1, args.top),
        raw_weekly_counts=_ler_totais_brutos_semanais(),
    )

    args.output_dir.mkdir(parents=True, exist_ok=True)
    for nome, frame in tabelas.items():
        frame.to_csv(args.output_dir / f"{nome}.csv", index=False, encoding="utf-8-sig")

    corr_row = tabelas["correlation"].iloc[0]
    print(json.dumps({
        "origem": "exportação do Data Mart",
        "posts": len(posts),
        "artigos": len(artigos),
        "semanas": len(tabelas["weekly"]),
        "pearson_r": corr_row["pearson_r"],
        "pearson_p": corr_row["pearson_p"],
        "spearman_rho": corr_row["spearman_rho"],
        "tabelas_geradas": list(tabelas.keys()),
        "output_dir": str(args.output_dir),
    }, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
