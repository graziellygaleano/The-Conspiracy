from __future__ import annotations

import argparse
import json
import sys
from collections import Counter
from pathlib import Path
from typing import Any

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import DUCKDB_PATH, OUTPUTS_DIR, POSTS_STATS_JSON, POSTS_TRATADOS_CSV, criar_pastas


def _para_semana(serie_datas: pd.Series) -> pd.Series:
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


def _correlacao_par(x: pd.Series, y: pd.Series) -> tuple[float, float, float, float]:
    from scipy import stats

    valid = pd.concat([x.reset_index(drop=True), y.reset_index(drop=True)], axis=1).dropna()
    if len(valid) < 3 or valid.iloc[:, 0].nunique() < 2 or valid.iloc[:, 1].nunique() < 2:
        return float("nan"), float("nan"), float("nan"), float("nan")
    pr, pp = stats.pearsonr(valid.iloc[:, 0], valid.iloc[:, 1])
    sr, sp = stats.spearmanr(valid.iloc[:, 0], valid.iloc[:, 1])
    return round(float(pr), 4), round(float(pp), 4), round(float(sr), 4), round(float(sp), 4)


def _analise_time_lag(weekly: pd.DataFrame) -> pd.DataFrame:
    linhas: list[dict[str, Any]] = []
    for col_art in ("article_count", "articles_efficacy", "articles_safety"):
        if col_art not in weekly:
            continue
        for col_post in ("post_count", "conspiracy_rate_per_1k"):
            if col_post not in weekly:
                continue
            for lag in (0, 1, 2, 3, 4):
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


def _comparar_distribuicoes(
    cont_artigos: Counter[str],
    cont_posts: Counter[str],
    nome_chave: str,
) -> pd.DataFrame:
    from scipy import stats

    chaves = sorted(set(cont_artigos.keys()) | set(cont_posts.keys()))
    if not chaves:
        return pd.DataFrame(columns=[
            nome_chave, "article_mentions", "article_pct", "post_mentions",
            "post_pct", "disproportion_ratio", "chi2_stat", "chi2_p_value",
        ])

    total_art = sum(cont_artigos.values())
    total_post = sum(cont_posts.values())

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


def gerar_analise_datamart(
    duckdb_path: Path = DUCKDB_PATH,
    raw_weekly_counts: dict[str, int] | None = None,
) -> dict[str, pd.DataFrame]:
    import duckdb
    from scipy import stats

    if not duckdb_path.exists():
        raise FileNotFoundError(
            f"Data Mart DuckDB não encontrado: {duckdb_path}. "
            "Execute `python etl/load_datamart.py` primeiro."
        )

    con = duckdb.connect(str(duckdb_path), read_only=True)
    try:
        posts_sem = con.execute("""
            SELECT
                strftime(date_trunc('week', TRY_CAST(COALESCE(NULLIF(date_day, ''), substr(published_at, 1, 10)) AS DATE)), '%Y-%m-%d') AS week_start,
                COUNT(*) AS post_count
            FROM fato_posts
            WHERE TRY_CAST(COALESCE(NULLIF(date_day, ''), substr(published_at, 1, 10)) AS DATE) IS NOT NULL
            GROUP BY 1
            ORDER BY 1
        """).df()

        artigos_sem = con.execute("""
            SELECT
                strftime(date_trunc('week', TRY_CAST(substr(publication_date, 1, 10) AS DATE)), '%Y-%m-%d') AS week_start,
                COUNT(*) AS article_count,
                SUM(CASE WHEN thematic_axis = 'efficacy_immunogenicity' THEN 1 ELSE 0 END) AS articles_efficacy,
                SUM(CASE WHEN thematic_axis = 'safety_adverse_events' THEN 1 ELSE 0 END) AS articles_safety
            FROM fato_artigos
            WHERE TRY_CAST(substr(publication_date, 1, 10) AS DATE) IS NOT NULL
            GROUP BY 1
            ORDER BY 1
        """).df()

        tec_posts_df = con.execute("""
            SELECT t.plataforma AS chave, COUNT(*) AS qtd
            FROM ponte_post_tecnologia p
            JOIN dim_tecnologia t ON t.sk_tecnologia = p.sk_tecnologia
            WHERE t.plataforma <> 'Não especificado'
            GROUP BY t.plataforma
        """).df()
        tec_artigos_df = con.execute("""
            SELECT t.plataforma AS chave, COUNT(*) AS qtd
            FROM ponte_artigo_tecnologia p
            JOIN dim_tecnologia t ON t.sk_tecnologia = p.sk_tecnologia
            WHERE t.plataforma <> 'Não especificado'
            GROUP BY t.plataforma
        """).df()

        fab_posts_df = con.execute("""
            SELECT t.fabricante AS chave, COUNT(*) AS qtd
            FROM ponte_post_tecnologia p
            JOIN dim_tecnologia t ON t.sk_tecnologia = p.sk_tecnologia
            WHERE t.fabricante <> 'Não especificado' AND t.fabricante NOT LIKE 'Genérico%'
            GROUP BY t.fabricante
        """).df()
        fab_artigos_df = con.execute("""
            SELECT t.fabricante AS chave, COUNT(*) AS qtd
            FROM ponte_artigo_tecnologia p
            JOIN dim_tecnologia t ON t.sk_tecnologia = p.sk_tecnologia
            WHERE t.fabricante <> 'Não especificado' AND t.fabricante NOT LIKE 'Genérico%'
            GROUP BY t.fabricante
        """).df()

        eng_posts = con.execute("""
            SELECT usa_termo_tecnico, total_engagement, engagement_score
            FROM fato_posts
        """).df()
        categories = con.execute("""
            SELECT
                primary_category AS category,
                COUNT(*) AS post_count,
                ROUND(AVG(total_engagement), 2) AS mean_engagement,
                SUM(total_engagement) AS total_engagement
            FROM fato_posts
            WHERE primary_category IS NOT NULL AND primary_category <> ''
            GROUP BY primary_category
            ORDER BY post_count DESC
        """).df()

        mat_tec_raw = con.execute("""
            SELECT f.primary_category AS category, t.plataforma AS grupo, COUNT(*) AS qtd
            FROM fato_posts f
            JOIN ponte_post_tecnologia p ON p.sk_post = f.sk_post
            JOIN dim_tecnologia t ON t.sk_tecnologia = p.sk_tecnologia
            WHERE t.plataforma <> 'Não especificado' AND f.primary_category IS NOT NULL
            GROUP BY 1, 2
        """).df()
        mat_fab_raw = con.execute("""
            SELECT f.primary_category AS category, t.fabricante AS grupo, COUNT(*) AS qtd
            FROM fato_posts f
            JOIN ponte_post_tecnologia p ON p.sk_post = f.sk_post
            JOIN dim_tecnologia t ON t.sk_tecnologia = p.sk_tecnologia
            WHERE t.fabricante <> 'Não especificado' AND t.fabricante NOT LIKE 'Genérico%'
              AND f.primary_category IS NOT NULL
            GROUP BY 1, 2
        """).df()
    finally:
        con.close()

    weekly = posts_sem.merge(artigos_sem, on="week_start", how="outer").fillna(0)
    for col in ("post_count", "article_count", "articles_efficacy", "articles_safety"):
        weekly[col] = weekly[col].astype("int64")
    brutos = raw_weekly_counts or {}
    weekly["raw_post_count"] = weekly["week_start"].map(lambda w: int(brutos.get(str(w), 0)))
    weekly["conspiracy_rate_per_1k"] = weekly.apply(
        lambda r: round((r["post_count"] / r["raw_post_count"]) * 1000, 3) if r["raw_post_count"] > 0 else float("nan"),
        axis=1,
    )
    weekly = weekly.sort_values("week_start").reset_index(drop=True)

    pr, pp, sr, sp = _correlacao_par(weekly["article_count"], weekly["post_count"])
    correlation = pd.DataFrame([{
        "weeks": len(weekly),
        "pearson_r": pr,
        "pearson_p": pp,
        "spearman_rho": sr,
        "spearman_p": sp,
    }])
    time_lag = _analise_time_lag(weekly)

    tecnologias = _comparar_distribuicoes(
        Counter(dict(zip(tec_artigos_df["chave"], tec_artigos_df["qtd"].astype(int)))),
        Counter(dict(zip(tec_posts_df["chave"], tec_posts_df["qtd"].astype(int)))),
        "technology",
    )
    fabricantes = _comparar_distribuicoes(
        Counter(dict(zip(fab_artigos_df["chave"], fab_artigos_df["qtd"].astype(int)))),
        Counter(dict(zip(fab_posts_df["chave"], fab_posts_df["qtd"].astype(int)))),
        "vaccine",
    )

    com = eng_posts[eng_posts["usa_termo_tecnico"].astype(bool)]
    sem = eng_posts[~eng_posts["usa_termo_tecnico"].astype(bool)]
    if len(com) > 0 and len(sem) > 0:
        u_stat, p_val = stats.mannwhitneyu(com["engagement_score"], sem["engagement_score"], alternative="two-sided")
        u_stat, p_val = round(float(u_stat), 2), round(float(p_val), 6)
    else:
        u_stat, p_val = float("nan"), float("nan")

    eng_tecnicos = pd.DataFrame([
        {
            "grupo": nome,
            "post_count": len(sub),
            "mean_total_engagement": round(float(sub["total_engagement"].mean()), 2) if len(sub) else 0.0,
            "median_total_engagement": round(float(sub["total_engagement"].median()), 2) if len(sub) else 0.0,
            "mean_engagement_score": round(float(sub["engagement_score"].mean()), 2) if len(sub) else 0.0,
            "median_engagement_score": round(float(sub["engagement_score"].median()), 2) if len(sub) else 0.0,
            "total_engagement_sum": int(sub["total_engagement"].sum()) if len(sub) else 0,
            "mannwhitney_u": u_stat,
            "mannwhitney_p": p_val,
        }
        for nome, sub in (("com_termo_tecnico", com), ("sem_termo_tecnico", sem))
    ])

    def _pivotar(df_raw: pd.DataFrame) -> pd.DataFrame:
        if df_raw.empty:
            return pd.DataFrame(columns=["category"])
        mat = df_raw.pivot_table(index="category", columns="grupo", values="qtd", fill_value=0, aggfunc="sum").astype(int)
        mat = mat.loc[mat.sum(axis=1).sort_values(ascending=False).index]
        mat = mat[mat.sum(axis=0).sort_values(ascending=False).index]
        return mat.reset_index()

    return {
        "weekly": weekly,
        "correlation": correlation,
        "time_lag": time_lag,
        "fabricantes_comparacao": fabricantes,
        "tecnologias_comparacao": tecnologias,
        "matriz_categoria_tecnologia": _pivotar(mat_tec_raw),
        "matriz_categoria_fabricante": _pivotar(mat_fab_raw),
        "engajamento_termos_tecnicos": eng_tecnicos,
        "category_engagement": categories,
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Gera análises estatísticas via SQL sobre o Data Mart DuckDB.")
    parser.add_argument("--db", type=Path, default=DUCKDB_PATH, help="Arquivo DuckDB do Data Mart.")
    parser.add_argument("--output-dir", type=Path, default=OUTPUTS_DIR / "analise")
    args = parser.parse_args()

    criar_pastas()
    brutos_semanais = _ler_totais_brutos_semanais()
    tabelas = gerar_analise_datamart(args.db, raw_weekly_counts=brutos_semanais)

    args.output_dir.mkdir(parents=True, exist_ok=True)
    for nome, df in tabelas.items():
        df.to_csv(args.output_dir / f"{nome}.csv", index=False, encoding="utf-8-sig")

    corr_row = tabelas["correlation"].iloc[0]
    print(json.dumps({
        "origem": f"datamart ({args.db.name})",
        "posts": int(tabelas["weekly"]["post_count"].sum()),
        "artigos": int(tabelas["weekly"]["article_count"].sum()),
        "semanas": len(tabelas["weekly"]),
        "pearson_r": corr_row["pearson_r"],
        "pearson_p": corr_row["pearson_p"],
        "spearman_rho": corr_row["spearman_rho"],
        "tabelas_geradas": list(tabelas.keys()),
        "output_dir": str(args.output_dir),
    }, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
