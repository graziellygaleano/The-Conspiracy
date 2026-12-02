"""Baixa metadados de artigos científicos sobre vacinas da COVID-19 via API do OpenAlex."""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

# Permite rodar direto via `python artigos/baixar_openalex.py`
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import REAIS_DIR, criar_pastas

API_URL = "https://api.openalex.org/works"
SAIDA_PADRAO = REAIS_DIR / "artigos-openAlex.csv"

BUSCA_PADRAO = (
    '("COVID-19 vaccine" OR "SARS-CoV-2 vaccine") AND '
    '(efficacy OR effectiveness OR safety OR "adverse events" OR '
    'Pfizer OR BNT162b2 OR Moderna OR "mRNA-1273" OR '
    'AstraZeneca OR ChAdOx1 OR Janssen OR Sinovac OR CoronaVac OR Sputnik OR Covaxin)'
)

CAMPOS_API = (
    "doi,title,publication_date,primary_location,authorships,"
    "abstract_inverted_index,keywords,concepts,type"
)

COLUNAS_CSV = [
    "doi",
    "title",
    "publication_date",
    "journal",
    "authors",
    "abstract",
    "keywords",
    "study_type",
]


def reconstruir_resumo(indice_invertido: dict[str, list[int]] | None) -> str:
    """Converte o abstract_inverted_index do OpenAlex em texto contínuo."""
    if not indice_invertido:
        return ""
    posicoes: list[tuple[int, str]] = []
    for palavra, indices in indice_invertido.items():
        for pos in indices:
            posicoes.append((pos, palavra))
    posicoes.sort(key=lambda item: item[0])
    return " ".join(palavra for _, palavra in posicoes)


def extrair_registro(obra: dict[str, Any]) -> dict[str, str]:
    """Extrai os campos padronizados de um item retornado pela API."""
    doi = (obra.get("doi") or "").replace("https://doi.org/", "").strip()
    titulo = (obra.get("title") or "").strip()
    data_pub = (obra.get("publication_date") or "").strip()

    local = obra.get("primary_location") or {}
    fonte = local.get("source") or {}
    periodico = (fonte.get("display_name") or "").strip()

    autores = [
        autoria["author"]["display_name"].strip()
        for autoria in (obra.get("authorships") or [])
        if (autoria.get("author") or {}).get("display_name")
    ]

    palavras = [
        kw["display_name"].strip()
        for kw in (obra.get("keywords") or [])
        if kw.get("display_name")
    ]
    if not palavras:
        palavras = [
            c["display_name"].strip()
            for c in (obra.get("concepts") or [])[:8]
            if c.get("display_name")
        ]

    return {
        "doi": doi,
        "title": titulo,
        "publication_date": data_pub,
        "journal": periodico,
        "authors": "; ".join(autores),
        "abstract": reconstruir_resumo(obra.get("abstract_inverted_index")),
        "keywords": "; ".join(palavras),
        "study_type": (obra.get("type") or "").strip(),
    }


def consultar_pagina(
    filtro: str,
    pagina: int | None = None,
    cursor: str | None = None,
    por_pagina: int = 200,
    api_key: str = "",
) -> dict[str, Any]:
    """Faz uma requisição GET paginada para a API do OpenAlex."""
    query: dict[str, Any] = {
        "filter": filtro,
        "per-page": por_pagina,
        "select": CAMPOS_API,
    }
    if cursor is not None:
        query["cursor"] = cursor
    elif pagina is not None:
        query["page"] = pagina
    if api_key:
        query["api_key"] = api_key

    params = urllib.parse.urlencode(query)
    req = urllib.request.Request(
        f"{API_URL}?{params}",
        headers={"User-Agent": "TheConspiracyBD2/1.0 (IFSP Jacarei)"},
    )
    for tentativa in range(6):
        try:
            with urllib.request.urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            if exc.code == 401:
                raise SystemExit(
                    "Erro 401 (Unauthorized) no OpenAlex: a paginação exigiu API key.\n"
                    "Crie uma chave gratuita em https://openalex.org/settings/api e adicione "
                    "OPENALEX_API_KEY=sua_chave no arquivo .env (ou passe --api-key sua_chave)."
                ) from exc
            if exc.code == 429 and tentativa < 5:
                try:
                    espera = max(1.0, float(exc.headers.get("Retry-After", "1")))
                except (TypeError, ValueError):
                    espera = 1.0
                print(f"Limite temporário do OpenAlex (429); aguardando {espera:g}s para tentar novamente.")
                time.sleep(espera)
                continue
            if exc.code in (502, 503, 504) and tentativa < 5:
                espera = min(2 ** tentativa, 30)
                print(f"OpenAlex respondeu {exc.code}; nova tentativa em {espera}s.")
                time.sleep(espera)
                continue
            raise


def baixar_artigos(
    saida_csv: Path = SAIDA_PADRAO,
    data_inicio: str = "2020-12-01",
    data_fim: str = "2021-11-30",
    limite: int = 5000,
    idioma: str = "en",
    busca: str = BUSCA_PADRAO,
    api_key: str = "",
) -> dict[str, Any]:
    """Baixa artigos do OpenAlex no período definido e grava em CSV."""
    criar_pastas()
    filtros = [
        f"from_publication_date:{data_inicio}",
        f"to_publication_date:{data_fim}",
        "type:article",
        f"title_and_abstract.search:{busca}",
    ]
    if idioma:
        filtros.append(f"language:{idioma}")
    filtro_str = ",".join(filtros)

    registros: list[dict[str, str]] = []
    total_disponivel = 0
    usar_cursor = bool(api_key)
    cursor: str | None = "*" if usar_cursor else None
    pagina = 1

    while True:
        dados = consultar_pagina(
            filtro_str,
            pagina=None if usar_cursor else pagina,
            cursor=cursor if usar_cursor else None,
            api_key=api_key,
        )
        meta = dados.get("meta") or {}
        if not total_disponivel:
            total_disponivel = int(meta.get("count") or 0)
            alvo = min(limite, total_disponivel) if limite > 0 else total_disponivel
            print(f"Total encontrado no OpenAlex: {total_disponivel} | Baixando até: {alvo}")

        resultados = dados.get("results") or []
        if not resultados:
            break

        for obra in resultados:
            registros.append(extrair_registro(obra))
            if limite > 0 and len(registros) >= limite:
                break

        print(f"Baixados: {len(registros)} artigos...")
        if limite > 0 and len(registros) >= limite:
            break
        if total_disponivel and len(registros) >= total_disponivel:
            break

        if usar_cursor:
            cursor = meta.get("next_cursor")
            if not cursor:
                break
        else:
            pagina += 1
            if pagina > 50:  # limite de 10.000 itens na paginação por página
                break

        # A busca booleana usa o limite mais restrito da API sem chave.
        time.sleep(1.1 if not api_key else 0.15)

    saida_csv.parent.mkdir(parents=True, exist_ok=True)
    with saida_csv.open("w", encoding="utf-8-sig", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=COLUNAS_CSV)
        writer.writeheader()
        writer.writerows(registros)

    return {
        "saida_csv": str(saida_csv),
        "periodo": f"{data_inicio} a {data_fim}",
        "total_disponivel_openalex": total_disponivel,
        "total_baixado": len(registros),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Baixa artigos de vacinas COVID-19 via API do OpenAlex.")
    parser.add_argument("--inicio", default="2020-12-01", help="Data inicial (YYYY-MM-DD).")
    parser.add_argument("--fim", default="2021-11-30", help="Data final (YYYY-MM-DD).")
    parser.add_argument("--limite", type=int, default=5000, help="Máximo de artigos (0 = baixar todos).")
    parser.add_argument("--idioma", default="en", help="Código do idioma (ex.: en, pt, ou vazio para todos).")
    parser.add_argument("--api-key", default=os.getenv("OPENALEX_API_KEY", ""), help="API key gratuita do OpenAlex.")
    parser.add_argument("--output", type=Path, default=SAIDA_PADRAO, help="Caminho do CSV de saída.")
    args = parser.parse_args()

    resumo = baixar_artigos(
        saida_csv=args.output,
        data_inicio=args.inicio,
        data_fim=args.fim,
        limite=args.limite,
        idioma=args.idioma,
        api_key=args.api_key.strip(),
    )
    print(json.dumps(resumo, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
