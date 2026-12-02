"""Tratamento básico da planilha de artigos: padronização de colunas, datas, nulos e duplicatas."""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path
from typing import Any

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import ARQUIVO_ARTIGOS, ARTIGOS_TRATADOS_CSV, criar_pastas

# Nomes comuns de colunas em bases como OpenAlex, PubMed, Crossref e Kaggle
COLUMN_ALIASES: dict[str, tuple[str, ...]] = {
    "doi": ("doi", "article_doi", "pmid", "id"),
    "title": ("title", "titulo", "article_title", "paper_title", "name"),
    "publication_date": (
        "publication_date", "pub_date", "date", "published_at",
        "data_publicacao", "publish_time", "publication_year", "year",
    ),
    "journal": ("journal", "periodico", "journal_name", "venue", "source", "journal/book"),
    "authors": ("authors", "autores", "author", "creators"),
    "abstract": ("abstract", "resumo", "summary", "description"),
    "keywords": ("keywords", "palavras_chave", "mesh_terms", "tags", "topics"),
    "vaccine_mentioned": ("vaccine_mentioned", "vaccine", "vacina", "vaccines"),
    "efficacy_reported": ("efficacy_reported", "efficacy", "eficacia", "effectiveness"),
    "study_type": ("study_type", "tipo_estudo", "publication_type", "type"),
    "thematic_axis": ("thematic_axis", "eixo_tematico", "theme", "topic"),
}


def _encontrar_coluna(columns: list[str], candidates: tuple[str, ...]) -> str | None:
    lowered = {col.strip().lower(): col for col in columns}
    for alias in candidates:
        if alias in lowered:
            return lowered[alias]
    return None


def _converter_data(raw_value: Any) -> pd.Timestamp | None:
    if raw_value is None or (isinstance(raw_value, float) and pd.isna(raw_value)):
        return None
    text = str(raw_value).strip()
    if not text:
        return None
    if re.fullmatch(r"\d{4}", text):
        text = f"{text}-01-01"
    elif re.fullmatch(r"\d{4}-\d{2}", text):
        text = f"{text}-01"
    ts = pd.to_datetime(text, errors="coerce")
    return None if pd.isna(ts) else ts


def ler_planilha_artigos(input_path: Path) -> pd.DataFrame:
    if not input_path.exists():
        raise FileNotFoundError(
            f"Planilha de artigos não encontrada: {input_path}. "
            "Verifique ARQUIVO_ARTIGOS no .env ou coloque o arquivo na pasta indicada."
        )
    suffix = input_path.suffix.lower()
    if suffix == ".csv":
        return pd.read_csv(input_path, low_memory=False)
    if suffix == ".jsonl":
        return pd.read_json(input_path, lines=True)
    if suffix == ".json":
        return pd.read_json(input_path)
    raise ValueError(f"Formato não suportado ({suffix}). Use .csv, .json ou .jsonl.")


def _texto_ou_nulo(row: pd.Series, col: str | None, limite: int | None = None) -> str | None:
    if not col or pd.isna(row[col]):
        return None
    val = str(row[col]).strip()
    if not val or val.lower() == "nan":
        return None
    return val[:limite] if limite else val


def padronizar_artigos(df: pd.DataFrame, source_name: str) -> pd.DataFrame:
    """Padroniza colunas, converte datas, gera DOI quando ausente e remove duplicatas."""
    if df.empty:
        return pd.DataFrame()

    cols = list(df.columns)
    mapped = {target: _encontrar_coluna(cols, aliases) for target, aliases in COLUMN_ALIASES.items()}

    if not mapped["title"]:
        raise ValueError(f"Falta uma coluna de título (ex.: title, titulo). Encontradas: {cols}")
    if not mapped["publication_date"]:
        raise ValueError(f"Falta uma coluna de data (ex.: publication_date, date, year). Encontradas: {cols}")

    records: list[dict[str, Any]] = []
    for _, row in df.iterrows():
        title = _texto_ou_nulo(row, mapped["title"], limite=1000)
        if not title:
            continue

        pub_ts = _converter_data(row[mapped["publication_date"]])
        if pub_ts is None:
            continue

        doi = _texto_ou_nulo(row, mapped["doi"], limite=255)
        if not doi:
            digest = hashlib.sha256(f"{title}|{pub_ts.strftime('%Y-%m-%d')}".encode("utf-8")).hexdigest()[:16]
            doi = f"no-doi-{digest}"

        records.append({
            "doi": doi,
            "title": title,
            "publication_date": pub_ts.strftime("%Y-%m-%d"),
            "publication_month": pub_ts.strftime("%Y-%m"),
            "journal": _texto_ou_nulo(row, mapped["journal"], limite=500),
            "authors": _texto_ou_nulo(row, mapped["authors"]),
            "abstract": _texto_ou_nulo(row, mapped["abstract"]),
            "keywords": _texto_ou_nulo(row, mapped["keywords"]),
            "vaccine_mentioned": _texto_ou_nulo(row, mapped["vaccine_mentioned"], limite=255),
            "efficacy_reported": _texto_ou_nulo(row, mapped["efficacy_reported"]),
            "study_type": _texto_ou_nulo(row, mapped["study_type"], limite=120),
            "thematic_axis": _texto_ou_nulo(row, mapped["thematic_axis"], limite=120),
            "source_file": source_name[:255],
        })

    normalized = pd.DataFrame(records)
    if not normalized.empty:
        normalized = normalized.drop_duplicates(subset=["doi"]).reset_index(drop=True)
    return normalized


def tratar_artigos(
    input_path: Path = ARQUIVO_ARTIGOS,
    output_csv: Path = ARTIGOS_TRATADOS_CSV,
) -> dict[str, Any]:
    """Lê a planilha bruta de artigos, padroniza colunas/datas e salva o CSV tratado."""
    criar_pastas()
    raw_df = ler_planilha_artigos(input_path)
    norm_df = padronizar_artigos(raw_df, source_name=input_path.name)

    output_csv.parent.mkdir(parents=True, exist_ok=True)
    norm_df.to_csv(output_csv, index=False, encoding="utf-8-sig")

    return {
        "input_file": str(input_path),
        "output_csv": str(output_csv),
        "total_raw_articles": len(raw_df),
        "total_treated_articles": len(norm_df),
        "discarded_or_duplicated": len(raw_df) - len(norm_df),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Trata e padroniza a planilha bruta de artigos científicos.")
    parser.add_argument("--input", type=Path, default=ARQUIVO_ARTIGOS, help="Planilha bruta de artigos.")
    parser.add_argument("--output", type=Path, default=ARTIGOS_TRATADOS_CSV, help="CSV tratado de saída.")
    args = parser.parse_args()

    resumo = tratar_artigos(input_path=args.input, output_csv=args.output)
    print(json.dumps(resumo, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
