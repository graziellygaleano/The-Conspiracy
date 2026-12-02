"""Tratamento básico da planilha de posts: limpeza, tipagem, datas e remoção de duplicatas."""

from __future__ import annotations

import argparse
import ast
import html
import json
import re
import sys
from pathlib import Path
from typing import Any

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import ARQUIVO_POSTS, POSTS_TRATADOS_CSV, criar_pastas

URL_RE = re.compile(r"https?://\S+")
MENTION_RE = re.compile(r"@\w+")
WHITESPACE_RE = re.compile(r"\s+")
INLINE_HASHTAG_RE = re.compile(r"#([A-Za-z0-9_]+)")

COLUNAS_ENTRADA = [
    "id", "user_name", "user_location", "user_followers", "user_verified",
    "date", "text", "hashtags", "source", "retweets", "favorites", "is_retweet",
]

COLUNAS_SAIDA = [
    "tweet_id", "published_at", "date_day", "year_month",
    "user_name", "user_location", "user_followers", "user_verified",
    "text", "clean_text", "hashtags", "retweets", "favorites", "source",
]


def extrair_hashtags(raw_hashtags: Any, text: str) -> list[str]:
    """Junta hashtags da coluna `hashtags` e do texto, normalizando em minúsculas."""
    tags: list[str] = []
    seen: set[str] = set()

    if isinstance(raw_hashtags, str) and raw_hashtags.strip():
        try:
            parsed = ast.literal_eval(raw_hashtags)
            if isinstance(parsed, (list, tuple)):
                for item in parsed:
                    norm = str(item).strip().lstrip("#").lower()
                    if norm and norm not in seen:
                        seen.add(norm)
                        tags.append(norm)
        except (ValueError, SyntaxError):
            for item in INLINE_HASHTAG_RE.findall(raw_hashtags):
                norm = item.lower()
                if norm not in seen:
                    seen.add(norm)
                    tags.append(norm)

    for item in INLINE_HASHTAG_RE.findall(text):
        norm = item.lower()
        if norm not in seen:
            seen.add(norm)
            tags.append(norm)

    return tags


def limpar_texto(text: str) -> str:
    """Remove URLs, menções, entidades HTML e espaços extras."""
    decoded = html.unescape(text or "")
    without_urls = URL_RE.sub(" ", decoded)
    without_mentions = MENTION_RE.sub(" ", without_urls)
    return WHITESPACE_RE.sub(" ", without_mentions).strip()


def tratar_posts(
    input_csv: Path = ARQUIVO_POSTS,
    output_csv: Path = POSTS_TRATADOS_CSV,
    chunksize: int = 50_000,
) -> dict[str, Any]:
    """Lê o CSV bruto de posts, padroniza tipos/datas/texto, remove duplicatas e salva CSV limpo."""
    criar_pastas()
    if not input_csv.exists():
        raise FileNotFoundError(
            f"Planilha de posts não encontrada: {input_csv}. "
            "Verifique ARQUIVO_POSTS no .env ou coloque o CSV na pasta indicada."
        )

    total_brutos = 0
    total_tratados = 0
    ids_vistos: set[str] = set()
    primeiro_bloco = True

    output_csv.parent.mkdir(parents=True, exist_ok=True)
    if output_csv.exists():
        output_csv.unlink()

    for chunk in pd.read_csv(
        input_csv,
        usecols=COLUNAS_ENTRADA,
        dtype={"id": "string", "text": "string", "hashtags": "string", "date": "string"},
        chunksize=chunksize,
        low_memory=False,
    ):
        total_brutos += len(chunk)
        chunk = chunk.dropna(subset=["id", "text", "date"]).copy()
        if chunk.empty:
            continue

        chunk["tweet_id"] = chunk["id"].astype(str).str.strip()
        chunk = chunk[~chunk["tweet_id"].isin(ids_vistos)].drop_duplicates(subset=["tweet_id"]).copy()
        if chunk.empty:
            continue

        datas = pd.to_datetime(chunk["date"], errors="coerce")
        chunk = chunk[datas.notna()].copy()
        datas = datas.loc[chunk.index]
        if chunk.empty:
            continue

        ids_vistos.update(chunk["tweet_id"].tolist())
        chunk["text"] = chunk["text"].astype(str)
        chunk["published_at"] = datas.dt.strftime("%Y-%m-%dT%H:%M:%SZ")
        chunk["date_day"] = datas.dt.strftime("%Y-%m-%d")
        chunk["year_month"] = datas.dt.strftime("%Y-%m")
        chunk["clean_text"] = chunk["text"].map(limpar_texto)
        chunk["hashtags"] = [
            json.dumps(extrair_hashtags(h, t), ensure_ascii=False)
            for h, t in zip(chunk["hashtags"], chunk["text"])
        ]

        for col in ("retweets", "favorites", "user_followers"):
            chunk[col] = pd.to_numeric(chunk[col], errors="coerce").fillna(0).astype(int)

        chunk["user_verified"] = (
            chunk["user_verified"].astype(str).str.strip().str.lower().isin({"true", "1", "yes"})
        )
        chunk["user_name"] = chunk["user_name"].fillna("unknown").astype(str)
        chunk["user_location"] = chunk["user_location"].fillna("").astype(str)
        chunk["source"] = chunk["source"].fillna("unknown").astype(str)

        chunk[COLUNAS_SAIDA].to_csv(
            output_csv,
            mode="w" if primeiro_bloco else "a",
            header=primeiro_bloco,
            index=False,
            encoding="utf-8-sig",
        )
        primeiro_bloco = False
        total_tratados += len(chunk)

    if primeiro_bloco:
        pd.DataFrame(columns=COLUNAS_SAIDA).to_csv(output_csv, index=False, encoding="utf-8-sig")

    return {
        "input_csv": str(input_csv),
        "output_csv": str(output_csv),
        "total_raw_posts": total_brutos,
        "total_treated_posts": total_tratados,
        "discarded_or_duplicated": total_brutos - total_tratados,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Trata e limpa a planilha bruta de posts.")
    parser.add_argument("--input", type=Path, default=ARQUIVO_POSTS, help="CSV bruto de posts.")
    parser.add_argument("--output", type=Path, default=POSTS_TRATADOS_CSV, help="CSV tratado de saída.")
    args = parser.parse_args()

    resumo = tratar_posts(input_csv=args.input, output_csv=args.output)
    print(json.dumps(resumo, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
