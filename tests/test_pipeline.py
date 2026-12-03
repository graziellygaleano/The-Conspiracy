from __future__ import annotations

import csv
import json
from pathlib import Path

import pandas as pd
import pytest

from analise.correlacao import gerar_analise_datamart
from analise.graficos import gerar_todos_graficos
from analise.resumo import ler_resumo
from artigos.baixar_openalex import baixar_artigos
from artigos.enviar_mysql import enviar_para_mysql
from artigos.filtrar import filtrar_artigos
from artigos.tratar import tratar_artigos
from config import MongoConfig, MySQLConfig
from posts.enviar_mongo import enviar_para_mongo
from posts.filtrar import filtrar_posts
from posts.tratar import tratar_posts


def _escrever_csv(path: Path, rows: list[dict]) -> None:
    pd.DataFrame(rows).to_csv(path, index=False)


@pytest.fixture
def dados_pipeline(tmp_path: Path) -> dict[str, Path]:
    posts_raw = tmp_path / "posts_raw.csv"
    _escrever_csv(
        posts_raw,
        [
            {"id": "p1", "user_name": "ana", "user_location": "BR", "user_followers": 10, "user_verified": "false", "date": "2021-01-10", "text": "Graphene poison shot VAERS mRNA Moderna #Vaccine", "hashtags": "[]", "source": "web", "retweets": 2, "favorites": 3, "is_retweet": False},
            {"id": "p2", "user_name": "bob", "user_location": "US", "user_followers": 20, "user_verified": "true", "date": "2021-02-10", "text": "5G microchip in the vaccine", "hashtags": "[]", "source": "web", "retweets": 1, "favorites": 4, "is_retweet": False},
            {"id": "p3", "user_name": "cat", "user_location": "US", "user_followers": 3, "user_verified": "false", "date": "2021-02-11", "text": "No 5G chip, just kidding 😂", "hashtags": "[]", "source": "web", "retweets": 0, "favorites": 1, "is_retweet": False},
            {"id": "p1", "user_name": "duplicate", "user_location": "US", "user_followers": 1, "user_verified": "false", "date": "2021-01-10", "text": "duplicate", "hashtags": "[]", "source": "web", "retweets": 0, "favorites": 0, "is_retweet": False},
        ],
    )
    articles_raw = tmp_path / "articles_raw.csv"
    _escrever_csv(
        articles_raw,
        [
            {"doi": "10.1/a", "title": "Vaccine efficacy and mRNA", "publication_date": "2021-01-15", "journal": "Journal A", "authors": "A", "abstract": "Clinical trial reports efficacy 95%", "keywords": "mRNA", "vaccine_mentioned": "Pfizer/BioNTech", "study_type": "article"},
            {"doi": "10.1/b", "title": "Vaccine safety", "publication_date": "2021-02-15", "journal": "Journal B", "authors": "B", "abstract": "Safety and adverse events", "keywords": "safety", "vaccine_mentioned": "Moderna", "study_type": "article"},
        ],
    )
    return {"root": tmp_path, "posts_raw": posts_raw, "articles_raw": articles_raw}


def test_posts_treatment_and_filtering(dados_pipeline: dict[str, Path]) -> None:
    treated = dados_pipeline["root"] / "posts_treated.csv"
    filtered = dados_pipeline["root"] / "posts_filtered.json"
    stats_path = dados_pipeline["root"] / "posts_stats.json"

    result = tratar_posts(dados_pipeline["posts_raw"], treated, chunksize=2)
    assert result["total_treated_posts"] == 3
    df = pd.read_csv(treated)
    assert df["tweet_id"].tolist() == ["p1", "p2", "p3"]
    assert df.iloc[0]["year_month"] == "2021-01"

    stats = filtrar_posts(treated, filtered, stats_path, chunksize=1)
    kept = json.loads(filtered.read_text(encoding="utf-8"))
    assert stats["total_posts_conspiracionistas"] == 2
    assert {row["tweet_id"] for row in kept} == {"p1", "p2"}
    assert all("conspiracy_categories" in row for row in kept)


def test_article_treatment_filter_and_mysql_dry_run(dados_pipeline: dict[str, Path]) -> None:
    treated = dados_pipeline["root"] / "articles_treated.csv"
    filtered = dados_pipeline["root"] / "articles_filtered.csv"
    stats = dados_pipeline["root"] / "articles_stats.json"

    assert tratar_artigos(dados_pipeline["articles_raw"], treated)["total_treated_articles"] == 2
    summary = filtrar_artigos(treated, filtered, stats)
    assert summary["total_artigos"] == 2
    loaded = enviar_para_mysql(filtered, MySQLConfig(database="test_db"), dry_run=True)
    assert loaded["dry_run"] is True
    assert loaded["rows_ready"] == 2
    assert "doi" in loaded["columns"]


def test_mongo_dry_run(dados_pipeline: dict[str, Path]) -> None:
    path = dados_pipeline["root"] / "posts.json"
    path.write_text(json.dumps([{"tweet_id": "x"}, {"tweet_id": "y"}]), encoding="utf-8")
    result = enviar_para_mongo(path, MongoConfig(database="test_db"), dry_run=True)
    assert result["documents_ready"] == 2
    assert result["collection"] == "posts"


def test_openalex_download_uses_mocked_pages(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from artigos import baixar_openalex as module

    calls = []

    def fake_page(*args, **kwargs):
        calls.append((args, kwargs))
        return {
            "meta": {"count": 1},
            "results": [{
                "doi": "https://doi.org/10.1/x", "title": "A title", "publication_date": "2021-01-01",
                "primary_location": {"source": {"display_name": "Journal"}},
                "authorships": [{"author": {"display_name": "Author"}}],
                "abstract_inverted_index": {"hello": [1], "world": [0]},
                "keywords": [{"display_name": "vaccine"}], "type": "article",
            }],
        }

    monkeypatch.setattr(module, "consultar_pagina", fake_page)
    monkeypatch.setattr(module.time, "sleep", lambda _: None)
    target = tmp_path / "openalex.csv"
    result = baixar_artigos(target, limite=5)
    rows = list(csv.DictReader(target.open(encoding="utf-8-sig", newline="")))
    assert result["total_baixado"] == 1
    assert rows[0]["doi"] == "10.1/x"
    assert rows[0]["abstract"] == "world hello"
    assert len(calls) == 1


def test_datamart_and_both_analysis_flows(dados_pipeline: dict[str, Path]) -> None:
    try:
        import duckdb
    except ImportError:
        pytest.skip("DuckDB native extension is blocked in this environment")
    from analise.correlacao import gerar_analise_datamart
    from etl.load_datamart import construir_datamart

    root = dados_pipeline["root"]
    posts_treated = root / "posts_treated.csv"
    posts_filtered = root / "posts_filtered.json"
    articles_treated = root / "articles_treated.csv"
    articles_filtered = root / "articles_filtered.csv"
    tratar_posts(dados_pipeline["posts_raw"], posts_treated)
    filtrar_posts(posts_treated, posts_filtered, root / "posts_stats.json")
    tratar_artigos(dados_pipeline["articles_raw"], articles_treated)
    filtrar_artigos(articles_treated, articles_filtered, root / "articles_stats.json")

    posts = pd.read_json(posts_filtered)
    articles = pd.read_csv(articles_filtered)
    db_path = root / "warehouse.duckdb"
    result = construir_datamart(posts, articles, db_path)
    assert result["table_counts"]["fato_posts"] == 2
    assert result["table_counts"]["fato_artigos"] == 2

    mart_tables = gerar_analise_datamart(db_path)
    assert set(mart_tables) >= {
        "weekly", "correlation", "time_lag",
        "tecnologias_comparacao", "fabricantes_comparacao",
        "matriz_categoria_tecnologia", "matriz_categoria_fabricante",
        "engajamento_termos_tecnicos", "category_engagement",
    }
    analise_dir = root / "mart_analise"
    analise_dir.mkdir()
    for name, frame in mart_tables.items():
        frame.to_csv(analise_dir / f"{name}.csv", index=False)
    graficos = gerar_todos_graficos(analise_dir, root / "mart_graficos")
    assert len(graficos) == 5
    assert all(p.exists() and p.stat().st_size > 0 for p in graficos)


def test_graph_generation_from_analysis_tables(dados_pipeline: dict[str, Path]) -> None:
    try:
        import duckdb
    except ImportError:
        pytest.skip("DuckDB native extension is blocked in this environment")
    from etl.load_datamart import construir_datamart

    root = dados_pipeline["root"]
    posts_treated = root / "posts_treated.csv"
    posts_filtered = root / "posts_filtered.json"
    articles_treated = root / "articles_treated.csv"
    articles_filtered = root / "articles_filtered.csv"
    tratar_posts(dados_pipeline["posts_raw"], posts_treated)
    filtrar_posts(posts_treated, posts_filtered, root / "posts_stats.json")
    tratar_artigos(dados_pipeline["articles_raw"], articles_treated)
    filtrar_artigos(articles_treated, articles_filtered, root / "articles_stats.json")
    db_path = root / "graphs.duckdb"
    construir_datamart(pd.read_json(posts_filtered), pd.read_csv(articles_filtered), db_path)
    dfs = gerar_analise_datamart(db_path)
    analysis_dir = root / "analysis"
    analysis_dir.mkdir()
    for name, frame in dfs.items():
        frame.to_csv(analysis_dir / f"{name}.csv", index=False)
    outputs = gerar_todos_graficos(analysis_dir, root / "graphs")
    assert len(outputs) == 5
    assert all(path.exists() and path.stat().st_size > 0 for path in outputs)


def test_local_loader_refuses_untagged_raw_posts(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from etl import load_datamart as module
    from etl.load_datamart import extrair_posts_local

    raw = tmp_path / "posts_tratados.json"
    raw.write_text('[{"tweet_id":"raw"}]', encoding="utf-8")

    monkeypatch.setattr(module, "POSTS_FILTRADOS_JSON", tmp_path / "posts_filtrados.json")
    with pytest.raises(FileNotFoundError):
        extrair_posts_local()


def test_missing_summary_is_explained(tmp_path: Path) -> None:
    with pytest.raises(FileNotFoundError, match="Execute"):
        ler_resumo(tmp_path / "missing.json", "python posts/filtrar.py")


def test_summary_process_combines_statistics(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import analise.resumo as module

    posts_path = tmp_path / "posts.json"
    articles_path = tmp_path / "articles.json"
    output_path = tmp_path / "summary.json"
    posts_path.write_text('{"total": 2}', encoding="utf-8")
    articles_path.write_text('{"total": 3}', encoding="utf-8")
    monkeypatch.setattr(module, "POSTS_STATS_JSON", posts_path)
    monkeypatch.setattr(module, "ARTIGOS_STATS_JSON", articles_path)
    monkeypatch.setattr(module, "ARQUIVO_RESUMO", output_path)
    module.main()
    result = json.loads(output_path.read_text(encoding="utf-8"))
    assert result == {"posts": {"total": 2}, "artigos": {"total": 3}}
