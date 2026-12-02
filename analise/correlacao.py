"""Cruza posts e artigos e gera análises estatísticas: time-lag, fabricante/tecnologia e termos técnicos."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import (
    ARTIGOS_FILTRADOS_CSV,
    OUTPUTS_DIR,
    POSTS_FILTRADOS_JSON,
    POSTS_STATS_JSON,
    POSTS_TRATADOS_CSV,
    MongoConfig,
    MySQLConfig,
    criar_pastas,
)
from posts.filtrar import detectar_tecnologias

TOKEN_RE = re.compile(r"(?u)\b[\w#'-]{3,}\b")
STOPWORDS = {
    "about", "after", "again", "against", "also", "been", "before", "being", "between",
    "both", "could", "covid", "covid19", "from", "have", "https", "into", "just",
    "more", "most", "other", "our", "out", "over", "same", "some", "such", "than",
    "that", "them", "then", "there", "these", "they", "this", "those", "their", "the",
    "with", "were", "what", "when", "where", "which", "while", "will", "would", "your",
}


def ler_posts_mongo(cfg: MongoConfig | None = None) -> pd.DataFrame:
    from pymongo import MongoClient

    config = cfg or MongoConfig()
    client = MongoClient(config.uri, serverSelectionTimeoutMS=5000)
    try:
        client.admin.command("ping")
        docs = list(client[config.database][config.collection].find({}, {"_id": 0}))
        return pd.DataFrame(docs)
    finally:
        client.close()


def ler_artigos_mysql(cfg: MySQLConfig | None = None) -> pd.DataFrame:
    import mysql.connector

    config = cfg or MySQLConfig()
    conn = mysql.connector.connect(
        host=config.host, port=config.port, user=config.user,
        password=config.password, database=config.database, connection_timeout=5,
    )
    try:
        return pd.read_sql("SELECT * FROM scientific_articles", conn)
    finally:
        conn.close()


def ler_posts_local(path: Path = POSTS_FILTRADOS_JSON) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(
            f"Posts filtrados não encontrados: {path}. Execute `python posts/tratar.py` e `python posts/filtrar.py` primeiro."
        )
    return pd.DataFrame(json.loads(path.read_text(encoding="utf-8")))


def ler_artigos_local(path: Path = ARTIGOS_FILTRADOS_CSV) -> pd.DataFrame:
    if not path.exists():
        raise FileNotFoundError(
            f"Artigos filtrados não encontrados: {path}. Execute `python artigos/tratar.py` e `python artigos/filtrar.py` primeiro."
        )
    return pd.read_csv(path, low_memory=False)


def _para_semana(serie_datas: pd.Series) -> pd.Series:
    """Converte datas para o início da semana (segunda-feira, YYYY-MM-DD)."""
    datas = pd.to_datetime(serie_datas, errors="coerce", utc=True).dt.tz_localize(None)
    return datas.dt.to_period("W-SUN").dt.start_time.dt.strftime("%Y-%m-%d")


def _ler_totais_brutos_semanais(
    stats_path: Path = POSTS_STATS_JSON,
    tratados_path: Path = POSTS_TRATADOS_CSV,
) -> dict[str, int]:
    if stats_path.exists():
        try:
            stats = json.loads(stats_path.read_text(encoding="utf-8"))
            brutos = stats.get("contagem_semanal_bruta") or stats.get("raw_weekly_counts")
            if brutos:
                return {str(k): int(v) for k, v in brutos.items()}
        except (json.JSONDecodeError, ValueError):
            pass
    if tratados_path.exists():
        df_datas = pd.read_csv(tratados_path, usecols=["date_day"], dtype="string")
        cont = _para_semana(df_datas["date_day"]).dropna().value_counts()
        return {str(k): int(v) for k, v in cont.items()}
    return {}


def _contagem_semanal(frame: pd.DataFrame, date_col: str, count_name: str) -> pd.DataFrame:
    if frame.empty or date_col not in frame:
        return pd.DataFrame(columns=["week_start", count_name])
    semanas = _para_semana(frame[date_col])
    return (
        semanas.dropna().value_counts().rename_axis("week_start").rename(count_name)
        .sort_index().reset_index()
    )


def _termos_frequentes(posts: pd.DataFrame, top_n: int) -> pd.DataFrame:
    counts: Counter[str] = Counter()
    if "clean_text" not in posts:
        return pd.DataFrame(columns=["term", "frequency"])
    for text in posts["clean_text"].dropna().astype(str):
        counts.update(
            token.lower() for token in TOKEN_RE.findall(text)
            if token.lower() not in STOPWORDS and not token.startswith("http")
        )
    return pd.DataFrame(counts.most_common(top_n), columns=["term", "frequency"])


def _correlacao_par(x: pd.Series, y: pd.Series) -> tuple[float, float, float, float]:
    """Calcula Pearson (r, p) e Spearman (rho, p) quando há variação e >= 3 pontos."""
    from scipy import stats

    valid = pd.concat([x.reset_index(drop=True), y.reset_index(drop=True)], axis=1).dropna()
    if len(valid) < 3 or valid.iloc[:, 0].nunique() < 2 or valid.iloc[:, 1].nunique() < 2:
        return float("nan"), float("nan"), float("nan"), float("nan")
    pr, pp = stats.pearsonr(valid.iloc[:, 0], valid.iloc[:, 1])
    sr, sp = stats.spearmanr(valid.iloc[:, 0], valid.iloc[:, 1])
    return round(float(pr), 4), round(float(pp), 4), round(float(sr), 4), round(float(sp), 4)


def _analise_time_lag(weekly: pd.DataFrame) -> pd.DataFrame:
    """Análise 1: correlação temporal semanal com defasagem de 0 a 4 semanas."""
    linhas: list[dict[str, Any]] = []
    series_artigos = ["article_count", "articles_efficacy", "articles_safety"]
    series_posts = ["post_count", "conspiracy_rate_per_1k"]

    for col_art in series_artigos:
        if col_art not in weekly:
            continue
        for col_post in series_posts:
            if col_post not in weekly:
                continue
            for lag in (0, 1, 2, 3, 4):
                # Artigos na semana t comparados com posts na semana t + lag
                x = weekly[col_art]
                y = weekly[col_post].shift(-lag)
                pr, pp, sr, sp = _correlacao_par(x, y)
                n_obs = int(pd.concat([x, y], axis=1).dropna().shape[0])
                linhas.append({
                    "article_series": col_art,
                    "post_series": col_post,
                    "lag_weeks": lag,
                    "weeks_compared": n_obs,
                    "pearson_r": pr,
                    "pearson_p": pp,
                    "spearman_rho": sr,
                    "spearman_p": sp,
                })
    return pd.DataFrame(linhas)


def _contar_lista_ou_texto(serie: pd.Series) -> Counter[str]:
    """Conta itens em coluna que pode ser lista (JSON/Mongo) ou string separada por `; ` (CSV/MySQL)."""
    counter: Counter[str] = Counter()
    for val in serie.dropna():
        if isinstance(val, list):
            counter.update(str(item).strip() for item in val if str(item).strip())
        else:
            texto = str(val).strip()
            if texto and texto.lower() != "nan":
                counter.update(item.strip() for item in texto.split(";") if item.strip())
    return counter


def _comparar_distribuicoes(
    cont_artigos: Counter[str],
    cont_posts: Counter[str],
    nome_chave: str,
) -> pd.DataFrame:
    """Análise 2: compara % em artigos vs. posts, razão de desproporção e teste Qui-Quadrado."""
    from scipy import stats

    chaves = sorted(set(cont_artigos.keys()) | set(cont_posts.keys()))
    if not chaves:
        return pd.DataFrame(columns=[
            nome_chave, "article_mentions", "article_pct", "post_mentions",
            "post_pct", "disproportion_ratio", "chi2_stat", "chi2_p_value",
        ])

    total_art = sum(cont_artigos.values())
    total_post = sum(cont_posts.values())

    # Qui-Quadrado sobre categorias com pelo menos 1 ocorrência em artigos e posts
    tabela_chi2 = [
        [cont_artigos.get(k, 0), cont_posts.get(k, 0)]
        for k in chaves
        if cont_artigos.get(k, 0) > 0 or cont_posts.get(k, 0) > 0
    ]
    if len(tabela_chi2) >= 2 and total_art > 0 and total_post > 0:
        chi2, p_val, _, _ = stats.chi2_contingency(tabela_chi2)
        chi2, p_val = round(float(chi2), 4), round(float(p_val), 6)
    else:
        chi2, p_val = float("nan"), float("nan")

    linhas: list[dict[str, Any]] = []
    for chave in chaves:
        a_cnt = cont_artigos.get(chave, 0)
        p_cnt = cont_posts.get(chave, 0)
        a_pct = round((a_cnt / total_art) * 100, 2) if total_art else 0.0
        p_pct = round((p_cnt / total_post) * 100, 2) if total_post else 0.0
        razao = round(p_pct / a_pct, 3) if a_pct > 0 else float("nan")
        linhas.append({
            nome_chave: chave,
            "article_mentions": a_cnt,
            "article_pct": a_pct,
            "post_mentions": p_cnt,
            "post_pct": p_pct,
            "disproportion_ratio": razao,
            "chi2_stat": chi2,
            "chi2_p_value": p_val,
        })
    return pd.DataFrame(linhas).sort_values("post_mentions", ascending=False).reset_index(drop=True)


def _analise_termos_tecnicos(posts: pd.DataFrame) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Análise 3: compara engajamento de posts com vs. sem termos técnicos (Mann-Whitney U)."""
    from scipy import stats

    col_vazia_grupos = pd.DataFrame(columns=[
        "grupo", "post_count", "mean_total_engagement", "median_total_engagement",
        "mean_engagement_score", "median_engagement_score", "total_engagement_sum",
        "mannwhitney_u", "mannwhitney_p",
    ])
    col_vazia_termos = pd.DataFrame(columns=[
        "technical_term", "post_count", "mean_total_engagement",
        "median_total_engagement", "mean_engagement_score", "median_engagement_score",
    ])
    if posts.empty or "usa_termo_tecnico" not in posts:
        return col_vazia_grupos, col_vazia_termos

    tmp = posts.copy()
    for col in ("total_engagement", "engagement_score"):
        tmp[col] = pd.to_numeric(tmp.get(col, 0), errors="coerce").fillna(0)

    com = tmp[tmp["usa_termo_tecnico"].astype(bool)]
    sem = tmp[~tmp["usa_termo_tecnico"].astype(bool)]

    if len(com) > 0 and len(sem) > 0:
        u_stat, p_val = stats.mannwhitneyu(com["engagement_score"], sem["engagement_score"], alternative="two-sided")
        u_stat, p_val = round(float(u_stat), 2), round(float(p_val), 6)
    else:
        u_stat, p_val = float("nan"), float("nan")

    grupos: list[dict[str, Any]] = []
    for nome, sub in (("com_termo_tecnico", com), ("sem_termo_tecnico", sem)):
        grupos.append({
            "grupo": nome,
            "post_count": len(sub),
            "mean_total_engagement": round(float(sub["total_engagement"].mean()), 2) if len(sub) else 0.0,
            "median_total_engagement": round(float(sub["total_engagement"].median()), 2) if len(sub) else 0.0,
            "mean_engagement_score": round(float(sub["engagement_score"].mean()), 2) if len(sub) else 0.0,
            "median_engagement_score": round(float(sub["engagement_score"].median()), 2) if len(sub) else 0.0,
            "total_engagement_sum": int(sub["total_engagement"].sum()) if len(sub) else 0,
            "mannwhitney_u": u_stat,
            "mannwhitney_p": p_val,
        })

    if "termos_tecnicos" in tmp:
        explodido = tmp.explode("termos_tecnicos").dropna(subset=["termos_tecnicos"])
        if not explodido.empty:
            por_termo = explodido.groupby("termos_tecnicos").agg(
                post_count=("tweet_id", "count"),
                mean_total_engagement=("total_engagement", "mean"),
                median_total_engagement=("total_engagement", "median"),
                mean_engagement_score=("engagement_score", "mean"),
                median_engagement_score=("engagement_score", "median"),
            ).reset_index().rename(columns={"termos_tecnicos": "technical_term"})
            for c in ("mean_total_engagement", "median_total_engagement", "mean_engagement_score", "median_engagement_score"):
                por_termo[c] = por_termo[c].round(2)
            por_termo = por_termo.sort_values("post_count", ascending=False).reset_index(drop=True)
        else:
            por_termo = col_vazia_termos
    else:
        por_termo = col_vazia_termos

    return pd.DataFrame(grupos), por_termo


def _matriz_categoria_grupo(posts: pd.DataFrame, col_grupo: str) -> pd.DataFrame:
    """Cruza categorias conspiratórias com tecnologia ou fabricante (tabela para mapa de calor)."""
    if posts.empty or "conspiracy_categories" not in posts or col_grupo not in posts:
        return pd.DataFrame()
    tmp = posts[["conspiracy_categories", col_grupo]].copy()
    tmp = tmp.explode("conspiracy_categories").dropna(subset=["conspiracy_categories"])
    tmp = tmp.explode(col_grupo).dropna(subset=[col_grupo]).reset_index(drop=True)
    if tmp.empty:
        return pd.DataFrame()
    matriz = pd.crosstab(tmp["conspiracy_categories"], tmp[col_grupo])
    matriz = matriz.loc[matriz.sum(axis=1).sort_values(ascending=False).index]
    matriz = matriz[matriz.sum(axis=0).sort_values(ascending=False).index]
    return matriz.reset_index().rename(columns={"conspiracy_categories": "category"})


def _garantir_tecnologias_artigos(artigos: pd.DataFrame) -> pd.DataFrame:
    """Deriva tecnologias_mencionadas caso os artigos venham do MySQL sem essa coluna."""
    if artigos.empty or "tecnologias_mencionadas" in artigos:
        return artigos
    df = artigos.copy()
    tecs: list[str | None] = []
    for _, row in df.iterrows():
        texto = f"{row.get('title', '')} {row.get('abstract', '')} {row.get('keywords', '')}"
        raw_vac = row.get("vaccine_mentioned")
        vacs = [v.strip() for v in str(raw_vac).split(";") if v.strip()] if pd.notna(raw_vac) else []
        lista = detectar_tecnologias(texto, vacs)
        tecs.append("; ".join(lista) if lista else None)
    df["tecnologias_mencionadas"] = tecs
    return df


def gerar_analise(
    posts: pd.DataFrame,
    artigos: pd.DataFrame,
    top_n: int = 30,
    raw_weekly_counts: dict[str, int] | None = None,
) -> dict[str, pd.DataFrame]:
    artigos = _garantir_tecnologias_artigos(artigos)

    # --- Série semanal alinhada (base da Análise 1) ---
    posts_semanal = _contagem_semanal(posts, "published_at", "post_count")
    artigos_semanal = _contagem_semanal(artigos, "publication_date", "article_count")

    if not artigos.empty and "thematic_axis" in artigos:
        art_eficacia = _contagem_semanal(
            artigos[artigos["thematic_axis"] == "efficacy_immunogenicity"],
            "publication_date",
            "articles_efficacy",
        )
        art_seguranca = _contagem_semanal(
            artigos[artigos["thematic_axis"] == "safety_adverse_events"],
            "publication_date",
            "articles_safety",
        )
    else:
        art_eficacia = pd.DataFrame(columns=["week_start", "articles_efficacy"])
        art_seguranca = pd.DataFrame(columns=["week_start", "articles_safety"])

    weekly = posts_semanal.merge(artigos_semanal, on="week_start", how="outer")
    weekly = weekly.merge(art_eficacia, on="week_start", how="outer")
    weekly = weekly.merge(art_seguranca, on="week_start", how="outer").fillna(0)
    for col in ("post_count", "article_count", "articles_efficacy", "articles_safety"):
        weekly[col] = weekly[col].astype("int64")

    brutos = raw_weekly_counts or {}
    weekly["raw_post_count"] = weekly["week_start"].map(lambda w: int(brutos.get(str(w), 0)))
    weekly["conspiracy_rate_per_1k"] = weekly.apply(
        lambda r: round((r["post_count"] / r["raw_post_count"]) * 1000, 3) if r["raw_post_count"] > 0 else float("nan"),
        axis=1,
    )
    weekly = weekly.sort_values("week_start").reset_index(drop=True)

    # --- Correlação geral (lag 0) + Time-lag semanal ---
    pr, pp, sr, sp = _correlacao_par(weekly["article_count"], weekly["post_count"])
    correlation = pd.DataFrame([{
        "weeks": len(weekly),
        "pearson_r": pr,
        "pearson_p": pp,
        "spearman_rho": sr,
        "spearman_p": sp,
    }])
    time_lag = _analise_time_lag(weekly)

    # --- Análise 2: Fabricantes e Tecnologias ---
    cont_fab_art = _contar_lista_ou_texto(artigos["vaccine_mentioned"]) if "vaccine_mentioned" in artigos else Counter()
    cont_fab_post = _contar_lista_ou_texto(posts["vaccines_mentioned"]) if "vaccines_mentioned" in posts else Counter()
    fabricantes = _comparar_distribuicoes(cont_fab_art, cont_fab_post, "vaccine")

    cont_tec_art = _contar_lista_ou_texto(artigos["tecnologias_mencionadas"]) if "tecnologias_mencionadas" in artigos else Counter()
    cont_tec_post = _contar_lista_ou_texto(posts["tecnologias_mencionadas"]) if "tecnologias_mencionadas" in posts else Counter()
    tecnologias = _comparar_distribuicoes(cont_tec_art, cont_tec_post, "technology")

    # --- Análise 3: Engajamento por termos técnicos + por categoria ---
    eng_tecnicos, eng_por_termo = _analise_termos_tecnicos(posts)

    if posts.empty:
        categories = pd.DataFrame(columns=["category", "post_count", "mean_engagement", "total_engagement"])
        engagement = pd.DataFrame()
    else:
        tmp = posts.copy()
        for col in ("total_engagement", "engagement_score", "retweets", "favorites"):
            if col in tmp:
                tmp[col] = pd.to_numeric(tmp[col], errors="coerce").fillna(0)
        if "conspiracy_categories" in tmp:
            exploded = tmp.explode("conspiracy_categories").dropna(subset=["conspiracy_categories"])
            categories = exploded.groupby("conspiracy_categories").agg(
                post_count=("tweet_id", "count"),
                mean_engagement=("total_engagement", "mean"),
                total_engagement=("total_engagement", "sum"),
            ).reset_index().rename(columns={"conspiracy_categories": "category"})
            categories["mean_engagement"] = categories["mean_engagement"].round(2)
            categories = categories.sort_values("post_count", ascending=False)
        else:
            categories = pd.DataFrame(columns=["category", "post_count", "mean_engagement", "total_engagement"])
        sort_col = "engagement_score" if "engagement_score" in tmp else "total_engagement"
        engagement = tmp.sort_values(sort_col, ascending=False).head(top_n)

    return {
        "weekly": weekly,
        "correlation": correlation,
        "time_lag": time_lag,
        "fabricantes_comparacao": fabricantes,
        "tecnologias_comparacao": tecnologias,
        "matriz_categoria_tecnologia": _matriz_categoria_grupo(posts, "tecnologias_mencionadas"),
        "matriz_categoria_fabricante": _matriz_categoria_grupo(posts, "vaccines_mentioned"),
        "engajamento_termos_tecnicos": eng_tecnicos,
        "engajamento_por_termo": eng_por_termo,
        "top_terms": _termos_frequentes(posts, top_n),
        "category_engagement": categories,
        "top_engagement": engagement,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Gera análises estatísticas entre artigos científicos e posts.")
    parser.add_argument("--bancos", action="store_true", help="Lê direto do MongoDB e MySQL em vez de dados/tratados/.")
    parser.add_argument("--top", type=int, default=30, help="Quantidade de termos e posts no ranking.")
    parser.add_argument("--output-dir", type=Path, default=OUTPUTS_DIR / "analise")
    args = parser.parse_args()

    criar_pastas()
    if args.bancos:
        posts = ler_posts_mongo()
        artigos = ler_artigos_mysql()
        origem = "mongodb + mysql"
    else:
        posts = ler_posts_local()
        artigos = ler_artigos_local()
        origem = "dados/tratados/"

    brutos_semanais = _ler_totais_brutos_semanais()
    tabelas = gerar_analise(posts, artigos, max(1, args.top), raw_weekly_counts=brutos_semanais)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    for nome, df in tabelas.items():
        df.to_csv(args.output_dir / f"{nome}.csv", index=False, encoding="utf-8-sig")

    corr_row = tabelas["correlation"].iloc[0]
    print(json.dumps({
        "origem": origem,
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
