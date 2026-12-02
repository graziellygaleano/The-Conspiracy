"""Exporta as fontes do DuckDB para os formatos esperados pela análise local."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import duckdb

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import DUCKDB_PATH, OUTPUTS_DIR


def exportar_entradas_analise(
    duckdb_path: Path = DUCKDB_PATH,
    output_dir: Path = OUTPUTS_DIR / "warehouse_export",
) -> dict[str, Any]:
    """Exporta stg_posts como JSON e stg_artigos como CSV para a análise existente."""
    if not duckdb_path.exists():
        raise FileNotFoundError(f"Data Mart não encontrado: {duckdb_path}")

    output_dir.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(duckdb_path), read_only=True)
    try:
        tabelas = {row[0] for row in con.execute("SHOW TABLES").fetchall()}
        faltando = {"stg_posts", "stg_artigos"} - tabelas
        if faltando:
            raise RuntimeError(
                "O Data Mart não contém as tabelas de origem para exportação: "
                f"{sorted(faltando)}. Recarregue-o com etl/load_datamart.py."
            )

        posts = con.execute("SELECT * FROM stg_posts").df()
        artigos = con.execute("SELECT * FROM stg_artigos").df()
    finally:
        con.close()

    posts_path = output_dir / "posts_filtrados.json"
    artigos_path = output_dir / "artigos_filtrados.csv"
    posts.to_json(posts_path, orient="records", force_ascii=False, indent=2, date_format="iso")
    artigos.to_csv(artigos_path, index=False, encoding="utf-8-sig")

    return {
        "duckdb_path": str(duckdb_path),
        "posts_path": str(posts_path),
        "posts_exportados": len(posts),
        "artigos_path": str(artigos_path),
        "artigos_exportados": len(artigos),
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Exporta dados do DuckDB nos formatos da análise local existente."
    )
    parser.add_argument("--db", type=Path, default=DUCKDB_PATH, help="Arquivo DuckDB de origem.")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=OUTPUTS_DIR / "warehouse_export",
        help="Pasta para os arquivos JSON/CSV exportados.",
    )
    args = parser.parse_args()
    print(json.dumps(exportar_entradas_analise(args.db, args.output_dir), ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
