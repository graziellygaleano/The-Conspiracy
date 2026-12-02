"""ETL de Carga (Load) para o Data Mart analítico local em DuckDB (Esquema Estrela).

Extrai os posts tratados do MongoDB e os artigos científicos tratados do MySQL
(com opção `--local` para ler diretamente de `dados/tratados/`), modela as
tabelas Dimensão, Fato e Ponte em Esquema Estrela e persiste em `the_conspiracy_dm.duckdb`.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

import pandas as pd
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    import duckdb

# Permite rodar direto via `python etl/load_datamart.py`
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import (
    ARTIGOS_FILTRADOS_CSV,
    ARTIGOS_TRATADOS_CSV,
    DUCKDB_PATH,
    POSTS_FILTRADOS_JSON,
    POSTS_TRATADOS_CSV,
    TRATADOS_DIR,
    MongoConfig,
    MySQLConfig,
)
from posts.filtrar import TECNOLOGIA_PATTERNS, TECNOLOGIA_POR_VACINA

_RE_MIOCARDITE_SEGURANCA = re.compile(
    r"\b(?:myocarditis|pericarditis|thrombocytopen|clot|vaers|adverse\s+event|safety|side\s+effect|anaphylaxis|guillain)\b",
    re.IGNORECASE,
)
_RE_GENETICA_MRNA = re.compile(
    r"\b(?:dna|gene\s+therapy|transhuman|alter\w*\s+dna|modify\w*\s+dna|mrna|lipid\s+nanoparticle)\b",
    re.IGNORECASE,
)
_RE_EFICACIA = re.compile(
    r"\b(?:efficacy|effectiveness|immunogenicity|neutralizing\s+antibod|protection|booster|phase\s*3)\b",
    re.IGNORECASE,
)
_RE_FERTILIDADE_SHEDDING = re.compile(
    r"\b(?:fertil|infertil|steriliz|pregnant|pregnancy|shedding|magnet|vaids)\b",
    re.IGNORECASE,
)
_RE_VARIANTES = re.compile(
    r"\b(?:variant|omicron|delta|alpha|beta|gamma|escape|waning\s+immunity)\b",
    re.IGNORECASE,
)

POST_CATEGORY_TO_TEMA: dict[str, str] = {
    "5g_microchip": "5G e Microchip",
    "graphene_toxins": "Grafeno e Toxinas",
    "bioweapon_depopulation": "Arma Biológica e Despopulação",
    "dna_transhumanism": "Alteração Genética e mRNA",
    "magnet_shedding_fertility": "Fertilidade, Magnetismo e Shedding",
    "elites_nwo_agenda": "Elites e Nova Ordem Mundial",
}

ARTICLE_AXIS_TO_TEMA: dict[str, str] = {
    "safety_adverse_events": "Segurança e Eventos Adversos",
    "efficacy_immunogenicity": "Eficácia e Imunogenicidade",
    "variants": "Variantes e Escape Imune",
    "hesitancy_misinformation": "Hesitação e Desinformação",
    "general_vaccine_research": "Pesquisa Geral de Vacinas",
}


def extrair_posts_mongo(cfg: MongoConfig | None = None) -> pd.DataFrame:
    """Extrai todos os posts tratados da coleção MongoDB."""
    from pymongo import MongoClient

    config = cfg or MongoConfig()
    client = MongoClient(config.uri, serverSelectionTimeoutMS=5000)
    try:
        client.admin.command("ping")
        docs = list(client[config.database][config.collection].find({}, {"_id": 0}))
        return pd.DataFrame(docs)
    finally:
        client.close()


def extrair_artigos_mysql(cfg: MySQLConfig | None = None) -> pd.DataFrame:
    """Extrai todos os artigos científicos da tabela scientific_articles no MySQL."""
    import mysql.connector

    config = cfg or MySQLConfig()
    conn = mysql.connector.connect(
        host=config.host,
        port=config.port,
        user=config.user,
        password=config.password,
        database=config.database,
        connection_timeout=5,
        use_pure=True,
    )
    try:
        cursor = conn.cursor(dictionary=True)
        cursor.execute("SELECT * FROM scientific_articles")
        return pd.DataFrame(cursor.fetchall())
    finally:
        conn.close()


def extrair_posts_local(path: Path | None = None) -> pd.DataFrame:
    """Lê somente posts filtrados; dados tratados ainda contêm posts não classificados."""
    candidatos = [path] if path is not None else [POSTS_FILTRADOS_JSON]
    for candidato in candidatos:
        if candidato.exists():
            if candidato.suffix.lower() == ".json":
                return pd.DataFrame(json.loads(candidato.read_text(encoding="utf-8")))
            return pd.read_csv(candidato, low_memory=False)
    raise FileNotFoundError(f"Nenhum arquivo de posts encontrado em: {candidatos}")


def extrair_artigos_local(path: Path | None = None) -> pd.DataFrame:
    """Fallback local: lê artigos filtrados/tratados de `dados/tratados/`."""
    candidatos = [path] if path is not None else [ARTIGOS_FILTRADOS_CSV, ARTIGOS_TRATADOS_CSV]
    for candidato in candidatos:
        if candidato.exists():
            return pd.read_csv(candidato, low_memory=False)
    raise FileNotFoundError(f"Nenhum arquivo de artigos encontrado em: {candidatos}")


def _classificar_tema_macro_post(primary_cat: str, text: str) -> str:
    """Mapeia o tema_macro do post, alinhando temas compartilháveis com artigos."""
    if _RE_MIOCARDITE_SEGURANCA.search(text):
        return "Segurança e Eventos Adversos"
    if primary_cat in POST_CATEGORY_TO_TEMA:
        return POST_CATEGORY_TO_TEMA[primary_cat]
    if _RE_GENETICA_MRNA.search(text):
        return "Alteração Genética e mRNA"
    if _RE_FERTILIDADE_SHEDDING.search(text):
        return "Fertilidade, Magnetismo e Shedding"
    return "Outros Temas"


def _classificar_tema_macro_artigo(thematic_axis: str, title: str, abstract: str, keywords: str) -> str:
    """Mapeia o tema_macro do artigo científico para a dimensão conformada dim_tema."""
    combined = f"{title} {abstract} {keywords}"
    if thematic_axis == "safety_adverse_events" or _RE_MIOCARDITE_SEGURANCA.search(combined):
        return "Segurança e Eventos Adversos"
    if _RE_GENETICA_MRNA.search(combined) and thematic_axis == "general_vaccine_research":
        return "Alteração Genética e mRNA"
    if _RE_FERTILIDADE_SHEDDING.search(combined) and thematic_axis == "general_vaccine_research":
        return "Fertilidade, Magnetismo e Shedding"
    if thematic_axis in ARTICLE_AXIS_TO_TEMA:
        return ARTICLE_AXIS_TO_TEMA[thematic_axis]
    if _RE_EFICACIA.search(combined):
        return "Eficácia e Imunogenicidade"
    if _RE_VARIANTES.search(combined):
        return "Variantes e Escape Imune"
    return "Pesquisa Geral de Vacinas"


def _resolver_tecnologias_documento(
    vacinas: list[str],
    tecnologias_explicitas: list[str],
    texto_completo: str,
) -> list[tuple[str, str]]:
    """Retorna lista única de pares (fabricante, plataforma) mencionados no documento."""
    pares: list[tuple[str, str]] = []
    plataformas_cobertas: set[str] = set()

    for vacina in vacinas:
        v_norm = vacina.strip()
        if not v_norm:
            continue
        plataforma = TECNOLOGIA_POR_VACINA.get(v_norm, "Outras")
        par = (v_norm, plataforma)
        if par not in pares:
            pares.append(par)
            plataformas_cobertas.add(plataforma)

    for tec in tecnologias_explicitas:
        t_norm = tec.strip()
        if t_norm and t_norm not in plataformas_cobertas:
            pares.append((f"Genérico ({t_norm})", t_norm))
            plataformas_cobertas.add(t_norm)

    for nome_tec, pattern in TECNOLOGIA_PATTERNS.items():
        if nome_tec not in plataformas_cobertas and pattern.search(texto_completo):
            pares.append((f"Genérico ({nome_tec})", nome_tec))
            plataformas_cobertas.add(nome_tec)

    if not pares:
        pares.append(("Não especificado", "Não especificado"))

    return pares


def _construir_dim_tempo(meses: list[str]) -> pd.DataFrame:
    """Constrói dim_tempo contínua (sem buracos) entre o menor e o maior ano_mes."""
    validos = sorted({m for m in meses if isinstance(m, str) and re.fullmatch(r"\d{4}-\d{2}", m)})
    if not validos:
        return pd.DataFrame(columns=["sk_tempo", "ano_mes", "ano", "mes", "indice_mes"])

    ano_ini, mes_ini = map(int, validos[0].split("-"))
    ano_fim, mes_fim = map(int, validos[-1].split("-"))
    idx_ini = ano_ini * 12 + mes_ini
    idx_fim = ano_fim * 12 + mes_fim

    rows = []
    for idx in range(idx_ini, idx_fim + 1):
        ano = (idx - 1) // 12
        mes = (idx - 1) % 12 + 1
        ano_mes = f"{ano:04d}-{mes:02d}"
        rows.append({
            "sk_tempo": ano * 100 + mes,
            "ano_mes": ano_mes,
            "ano": ano,
            "mes": mes,
            "indice_mes": idx,
        })
    return pd.DataFrame(rows)


def _filtrar_periodo(
    df: pd.DataFrame,
    colunas_data: tuple[str, ...],
    data_inicio: str | None,
    data_fim: str | None,
) -> pd.DataFrame:
    """Aplica limites inclusivos de data a um conjunto de origem."""
    if df.empty or (data_inicio is None and data_fim is None):
        return df.copy()

    coluna = next((c for c in colunas_data if c in df.columns), None)
    if coluna is None:
        raise ValueError(f"Nenhuma coluna de data encontrada entre {colunas_data}.")

    datas = pd.to_datetime(df[coluna], errors="coerce", utc=True).dt.date
    mascara = pd.Series(True, index=df.index)
    if data_inicio:
        mascara &= datas >= pd.Timestamp(data_inicio).date()
    if data_fim:
        mascara &= datas <= pd.Timestamp(data_fim).date()
    return df.loc[mascara.fillna(False)].copy()


def _criar_schema_duckdb(con: "duckdb.DuckDBPyConnection") -> None:
    """Cria as tabelas do Esquema Estrela no DuckDB (DDL idempotente)."""
    con.execute("""
        DROP TABLE IF EXISTS stg_posts;
        DROP TABLE IF EXISTS stg_artigos;
        DROP TABLE IF EXISTS ponte_post_tecnologia;
        DROP TABLE IF EXISTS ponte_artigo_tecnologia;
        DROP TABLE IF EXISTS fato_posts;
        DROP TABLE IF EXISTS fato_artigos;
        DROP TABLE IF EXISTS dim_tempo;
        DROP TABLE IF EXISTS dim_tecnologia;
        DROP TABLE IF EXISTS dim_tema;

        CREATE TABLE dim_tempo (
            sk_tempo   INTEGER PRIMARY KEY,
            ano_mes    VARCHAR NOT NULL UNIQUE,
            ano        INTEGER NOT NULL,
            mes        INTEGER NOT NULL,
            indice_mes INTEGER NOT NULL UNIQUE
        );

        CREATE TABLE dim_tecnologia (
            sk_tecnologia INTEGER PRIMARY KEY,
            fabricante    VARCHAR NOT NULL,
            plataforma    VARCHAR NOT NULL,
            UNIQUE (fabricante, plataforma)
        );

        CREATE TABLE dim_tema (
            sk_tema           INTEGER PRIMARY KEY,
            tema_macro        VARCHAR NOT NULL,
            grupo_vocabulario VARCHAR NOT NULL,
            UNIQUE (tema_macro, grupo_vocabulario)
        );

        CREATE TABLE fato_posts (
            sk_post                  INTEGER PRIMARY KEY,
            tweet_id                 VARCHAR NOT NULL UNIQUE,
            sk_tempo                 INTEGER NOT NULL REFERENCES dim_tempo(sk_tempo),
            sk_tema                  INTEGER NOT NULL REFERENCES dim_tema(sk_tema),
            published_at             VARCHAR,
            date_day                 VARCHAR,
            primary_category         VARCHAR,
            usa_termo_tecnico        BOOLEAN NOT NULL,
            curtidas                 INTEGER NOT NULL,
            retweets                 INTEGER NOT NULL,
            total_engagement         INTEGER NOT NULL,
            engagement_score         INTEGER NOT NULL,
            user_followers           INTEGER NOT NULL,
            user_verified            BOOLEAN NOT NULL,
            total_mencoes_tecnologia INTEGER NOT NULL
        );

        CREATE TABLE fato_artigos (
            sk_artigo                INTEGER PRIMARY KEY,
            doi                      VARCHAR NOT NULL UNIQUE,
            sk_tempo                 INTEGER NOT NULL REFERENCES dim_tempo(sk_tempo),
            sk_tema                  INTEGER NOT NULL REFERENCES dim_tema(sk_tema),
            publication_date         VARCHAR,
            journal                  VARCHAR,
            study_type               VARCHAR,
            thematic_axis            VARCHAR,
            efficacy_reported        DOUBLE,
            total_mencoes_tecnologia INTEGER NOT NULL
        );

        CREATE TABLE ponte_post_tecnologia (
            sk_post       INTEGER NOT NULL REFERENCES fato_posts(sk_post),
            sk_tecnologia INTEGER NOT NULL REFERENCES dim_tecnologia(sk_tecnologia),
            fator_peso    DOUBLE NOT NULL,
            PRIMARY KEY (sk_post, sk_tecnologia)
        );

        CREATE TABLE ponte_artigo_tecnologia (
            sk_artigo     INTEGER NOT NULL REFERENCES fato_artigos(sk_artigo),
            sk_tecnologia INTEGER NOT NULL REFERENCES dim_tecnologia(sk_tecnologia),
            fator_peso    DOUBLE NOT NULL,
            PRIMARY KEY (sk_artigo, sk_tecnologia)
        );
    """)


def construir_datamart(
    posts_df: pd.DataFrame,
    artigos_df: pd.DataFrame,
    duckdb_path: Path = DUCKDB_PATH,
    data_inicio: str | None = None,
    data_fim: str | None = None,
) -> dict[str, Any]:
    """Transforma os DataFrames de posts e artigos em Esquema Estrela e persiste no DuckDB."""
    import duckdb

    # Mantém cópias completas das fontes para exportação e conferência da análise
    # local, além das tabelas dimensionais/fato do esquema estrela.
    posts_origem = _filtrar_periodo(posts_df, ("published_at", "date_day"), data_inicio, data_fim)
    artigos_origem = _filtrar_periodo(artigos_df, ("publication_date",), data_inicio, data_fim)
    if "efficacy_reported" in artigos_origem.columns:
        # Decimal do MySQL pode ser inferido pelo DuckDB com precisão estreita
        # antes de encontrar o valor 100.00; FLOAT preserva esse valor no staging.
        artigos_origem["efficacy_reported"] = pd.to_numeric(
            artigos_origem["efficacy_reported"], errors="coerce"
        ).astype("Float64")
    posts = posts_origem.copy()
    artigos = artigos_origem.copy()

    if not posts.empty:
        if "year_month" not in posts.columns:
            posts["year_month"] = pd.to_datetime(posts["published_at"], errors="coerce").dt.strftime("%Y-%m")
        posts = posts[posts["year_month"].astype(str).str.match(r"^\d{4}-\d{2}$", na=False)].copy()

    if not artigos.empty:
        if "publication_month" not in artigos.columns:
            artigos["publication_month"] = pd.to_datetime(artigos["publication_date"], errors="coerce").dt.strftime("%Y-%m")
        artigos = artigos[artigos["publication_month"].astype(str).str.match(r"^\d{4}-\d{2}$", na=False)].copy()

    todos_meses = (
        (posts["year_month"].tolist() if not posts.empty else [])
        + (artigos["publication_month"].tolist() if not artigos.empty else [])
    )
    dim_tempo_df = _construir_dim_tempo(todos_meses)
    tempo_lookup = dict(zip(dim_tempo_df["ano_mes"], dim_tempo_df["sk_tempo"]))

    tema_keys: dict[tuple[str, str], int] = {}
    tec_keys: dict[tuple[str, str], int] = {}

    def get_sk_tema(tema_macro: str, grupo_vocabulario: str) -> int:
        chave = (tema_macro, grupo_vocabulario)
        if chave not in tema_keys:
            tema_keys[chave] = len(tema_keys) + 1
        return tema_keys[chave]

    def get_sk_tec(fabricante: str, plataforma: str) -> int:
        chave = (fabricante, plataforma)
        if chave not in tec_keys:
            tec_keys[chave] = len(tec_keys) + 1
        return tec_keys[chave]

    fato_posts_rows: list[dict[str, Any]] = []
    ponte_post_rows: list[dict[str, Any]] = []

    if not posts.empty:
        posts = posts.drop_duplicates(subset=["tweet_id"]).reset_index(drop=True)
        for idx, row in posts.iterrows():
            sk_post = idx + 1
            sk_tempo = tempo_lookup[str(row["year_month"])]

            primary_cat = str(row.get("primary_category") or "")
            texto = str(row.get("clean_text") or row.get("text") or "")
            usa_tec = bool(row.get("usa_termo_tecnico", False))
            grupo_vocab = "Técnico-Científico" if usa_tec else "Genérico"
            tema_macro = _classificar_tema_macro_post(primary_cat, texto)
            sk_tema = get_sk_tema(tema_macro, grupo_vocab)

            vacinas_raw = row.get("vaccines_mentioned")
            vacinas = vacinas_raw if isinstance(vacinas_raw, list) else []
            tecs_raw = row.get("tecnologias_mencionadas")
            tecs = tecs_raw if isinstance(tecs_raw, list) else []

            pares_tec = _resolver_tecnologias_documento(vacinas, tecs, texto)
            total_mencoes = len(pares_tec)
            peso = 1.0 / total_mencoes

            curtidas = int(pd.to_numeric(row.get("favorites", 0), errors="coerce") or 0)
            retweets = int(pd.to_numeric(row.get("retweets", 0), errors="coerce") or 0)
            total_eng = int(pd.to_numeric(row.get("total_engagement", curtidas + retweets), errors="coerce") or 0)
            eng_score = int(pd.to_numeric(row.get("engagement_score", retweets * 2 + curtidas), errors="coerce") or 0)
            followers = int(pd.to_numeric(row.get("user_followers", 0), errors="coerce") or 0)

            fato_posts_rows.append({
                "sk_post": sk_post,
                "tweet_id": str(row["tweet_id"]),
                "sk_tempo": sk_tempo,
                "sk_tema": sk_tema,
                "published_at": str(row.get("published_at") or ""),
                "date_day": str(row.get("date_day") or ""),
                "primary_category": primary_cat,
                "usa_termo_tecnico": usa_tec,
                "curtidas": curtidas,
                "retweets": retweets,
                "total_engagement": total_eng,
                "engagement_score": eng_score,
                "user_followers": followers,
                "user_verified": bool(row.get("user_verified", False)),
                "total_mencoes_tecnologia": total_mencoes,
            })

            for fab, plat in pares_tec:
                ponte_post_rows.append({
                    "sk_post": sk_post,
                    "sk_tecnologia": get_sk_tec(fab, plat),
                    "fator_peso": peso,
                })

    fato_artigos_rows: list[dict[str, Any]] = []
    ponte_artigo_rows: list[dict[str, Any]] = []

    if not artigos.empty:
        artigos = artigos.drop_duplicates(subset=["doi"]).reset_index(drop=True)
        for idx, row in artigos.iterrows():
            sk_artigo = idx + 1
            sk_tempo = tempo_lookup[str(row["publication_month"])]

            title = str(row.get("title") or "")
            abstract = str(row.get("abstract") or "") if pd.notna(row.get("abstract")) else ""
            keywords = str(row.get("keywords") or "") if pd.notna(row.get("keywords")) else ""
            axis = str(row.get("thematic_axis") or "general_vaccine_research")
            tema_macro = _classificar_tema_macro_artigo(axis, title, abstract, keywords)
            sk_tema = get_sk_tema(tema_macro, "Científico")

            raw_vac = row.get("vaccine_mentioned")
            vacinas = (
                [v.strip() for v in str(raw_vac).split(";") if v.strip()]
                if raw_vac is not None and pd.notna(raw_vac) and str(raw_vac).strip()
                else []
            )
            pares_tec = _resolver_tecnologias_documento(vacinas, [], f"{title} {abstract} {keywords}")
            total_mencoes = len(pares_tec)
            peso = 1.0 / total_mencoes

            eff = row.get("efficacy_reported")
            eff_val = float(eff) if eff is not None and pd.notna(eff) else None

            fato_artigos_rows.append({
                "sk_artigo": sk_artigo,
                "doi": str(row["doi"]),
                "sk_tempo": sk_tempo,
                "sk_tema": sk_tema,
                "publication_date": str(row.get("publication_date") or ""),
                "journal": str(row["journal"]) if pd.notna(row.get("journal")) else None,
                "study_type": str(row["study_type"]) if pd.notna(row.get("study_type")) else None,
                "thematic_axis": axis,
                "efficacy_reported": eff_val,
                "total_mencoes_tecnologia": total_mencoes,
            })

            for fab, plat in pares_tec:
                ponte_artigo_rows.append({
                    "sk_artigo": sk_artigo,
                    "sk_tecnologia": get_sk_tec(fab, plat),
                    "fator_peso": peso,
                })

    dim_tema_df = pd.DataFrame([
        {"sk_tema": sk, "tema_macro": k[0], "grupo_vocabulario": k[1]}
        for k, sk in tema_keys.items()
    ])
    dim_tec_df = pd.DataFrame([
        {"sk_tecnologia": sk, "fabricante": k[0], "plataforma": k[1]}
        for k, sk in tec_keys.items()
    ])
    fato_posts_df = pd.DataFrame(fato_posts_rows)
    fato_artigos_df = pd.DataFrame(fato_artigos_rows)
    ponte_post_df = pd.DataFrame(ponte_post_rows)
    ponte_artigo_df = pd.DataFrame(ponte_artigo_rows)

    duckdb_path.parent.mkdir(parents=True, exist_ok=True)
    con = duckdb.connect(str(duckdb_path))
    try:
        _criar_schema_duckdb(con)
        for table_name, frame in [
            ("stg_posts", posts_origem),
            ("stg_artigos", artigos_origem),
        ]:
            con.register("_tmp_source_df", frame)
            con.execute(f"CREATE TABLE {table_name} AS SELECT * FROM _tmp_source_df")
            con.unregister("_tmp_source_df")

        for table_name, frame in [
            ("dim_tempo", dim_tempo_df),
            ("dim_tecnologia", dim_tec_df),
            ("dim_tema", dim_tema_df),
            ("fato_posts", fato_posts_df),
            ("fato_artigos", fato_artigos_df),
            ("ponte_post_tecnologia", ponte_post_df),
            ("ponte_artigo_tecnologia", ponte_artigo_df),
        ]:
            if not frame.empty:
                con.register("_tmp_df", frame)
                con.execute(f"INSERT INTO {table_name} SELECT * FROM _tmp_df")
                con.unregister("_tmp_df")

        counts = {
            t: con.execute(f"SELECT COUNT(*) FROM {t}").fetchone()[0]
            for t in (
                "dim_tempo", "dim_tecnologia", "dim_tema",
                "fato_posts", "fato_artigos",
                "ponte_post_tecnologia", "ponte_artigo_tecnologia",
                "stg_posts", "stg_artigos",
            )
        }
    finally:
        con.close()

    return {
        "duckdb_path": str(duckdb_path),
        "table_counts": counts,
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Carrega dados do MongoDB e MySQL para o Data Mart DuckDB (Esquema Estrela)."
    )
    parser.add_argument(
        "--local",
        action="store_true",
        help="Lê de dados/tratados/ em vez de conectar ao MongoDB e MySQL.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=DUCKDB_PATH,
        help=f"Caminho do arquivo DuckDB (padrão: {DUCKDB_PATH}).",
    )
    parser.add_argument("--inicio", default="2020-01-01", help="Início inclusivo do período (YYYY-MM-DD).")
    parser.add_argument("--fim", default="2022-12-31", help="Fim inclusivo do período (YYYY-MM-DD).")
    args = parser.parse_args()

    if args.local:
        posts_df = extrair_posts_local()
        artigos_df = extrair_artigos_local()
    else:
        posts_df = extrair_posts_mongo()
        artigos_df = extrair_artigos_mysql()

    resumo = construir_datamart(
        posts_df=posts_df,
        artigos_df=artigos_df,
        duckdb_path=args.output,
        data_inicio=args.inicio,
        data_fim=args.fim,
    )
    print(json.dumps(resumo, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
