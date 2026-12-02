"""Análise estatística e séries temporais locais sobre o Data Mart DuckDB.

Conecta ao arquivo `the_conspiracy_dm.duckdb` em modo somente leitura, executa
as consultas SQL no Esquema Estrela, roda os testes estatísticos em Pandas/SciPy
e salva tabelas em `outputs/tables/` e gráficos em `outputs/figures/`.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

import duckdb
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd
import seaborn as sns
from scipy import stats

# Permite rodar direto via `python analise/analise_datamart.py`
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import DUCKDB_PATH, OUTPUTS_DIR

sns.set_theme(style="whitegrid", palette="deep")

SQL_Q1_SERIE_MENSAL = """
WITH posts_mensal AS (
    SELECT sk_tempo, COUNT(*) AS total_posts
    FROM fato_posts
    GROUP BY sk_tempo
),
artigos_mensal AS (
    SELECT sk_tempo, COUNT(*) AS total_artigos
    FROM fato_artigos
    GROUP BY sk_tempo
)
SELECT
    t.ano_mes,
    t.ano,
    t.mes,
    t.indice_mes,
    COALESCE(a.total_artigos, 0) AS total_artigos,
    COALESCE(p.total_posts, 0)   AS total_posts
FROM dim_tempo t
LEFT JOIN artigos_mensal a ON a.sk_tempo = t.sk_tempo
LEFT JOIN posts_mensal p   ON p.sk_tempo = t.sk_tempo
ORDER BY t.indice_mes ASC;
"""

SQL_Q2_TEMAS_TEMPO = """
WITH artigos_tema AS (
    SELECT f.sk_tempo, tm.tema_macro, COUNT(*) AS qtd_artigos
    FROM fato_artigos f
    JOIN dim_tema tm ON tm.sk_tema = f.sk_tema
    GROUP BY f.sk_tempo, tm.tema_macro
),
posts_tema AS (
    SELECT f.sk_tempo, tm.tema_macro, COUNT(*) AS qtd_posts
    FROM fato_posts f
    JOIN dim_tema tm ON tm.sk_tema = f.sk_tema
    GROUP BY f.sk_tempo, tm.tema_macro
),
temas_distintos AS (
    SELECT DISTINCT tema_macro FROM dim_tema
)
SELECT
    t.indice_mes,
    t.ano_mes,
    td.tema_macro,
    COALESCE(a.qtd_artigos, 0) AS qtd_artigos,
    COALESCE(p.qtd_posts, 0)   AS qtd_posts
FROM dim_tempo t
CROSS JOIN temas_distintos td
LEFT JOIN artigos_tema a ON a.sk_tempo = t.sk_tempo AND a.tema_macro = td.tema_macro
LEFT JOIN posts_tema   p ON p.sk_tempo = t.sk_tempo AND p.tema_macro = td.tema_macro
ORDER BY td.tema_macro, t.indice_mes;
"""

SQL_Q3_TECNOLOGIA = """
WITH posts_tec AS (
    SELECT sk_tecnologia, SUM(fator_peso) AS posts_ponderados
    FROM ponte_post_tecnologia
    GROUP BY sk_tecnologia
),
artigos_tec AS (
    SELECT sk_tecnologia, SUM(fator_peso) AS artigos_ponderados
    FROM ponte_artigo_tecnologia
    GROUP BY sk_tecnologia
)
SELECT
    tec.plataforma,
    tec.fabricante,
    ROUND(COALESCE(p.posts_ponderados, 0.0), 4)   AS posts_ponderados,
    ROUND(COALESCE(a.artigos_ponderados, 0.0), 4) AS artigos_ponderados
FROM dim_tecnologia tec
LEFT JOIN posts_tec p   ON p.sk_tecnologia = tec.sk_tecnologia
LEFT JOIN artigos_tec a ON a.sk_tecnologia = tec.sk_tecnologia
WHERE tec.plataforma <> 'Não especificado'
ORDER BY posts_ponderados DESC;
"""

SQL_Q4_ENGAJAMENTO = """
SELECT
    tm.grupo_vocabulario,
    tm.tema_macro,
    p.curtidas,
    p.retweets,
    p.total_engagement,
    p.engagement_score
FROM fato_posts p
JOIN dim_tema tm ON tm.sk_tema = p.sk_tema
WHERE tm.grupo_vocabulario IN ('Técnico-Científico', 'Genérico');
"""


def executar_analises(
    duckdb_path: Path = DUCKDB_PATH,
    tables_dir: Path = OUTPUTS_DIR / "tables",
    figures_dir: Path = OUTPUTS_DIR / "figures",
) -> dict[str, Any]:
    """Executa as 4 análises sobre o Data Mart DuckDB e exporta tabelas e gráficos."""
    if not duckdb_path.exists():
        raise FileNotFoundError(
            f"Data Mart DuckDB não encontrado em {duckdb_path}. "
            "Execute `python etl/load_datamart.py --local` primeiro."
        )

    tables_dir.mkdir(parents=True, exist_ok=True)
    figures_dir.mkdir(parents=True, exist_ok=True)

    con = duckdb.connect(str(duckdb_path), read_only=True)
    try:
        df_q1 = con.execute(SQL_Q1_SERIE_MENSAL).df()
        df_q2 = con.execute(SQL_Q2_TEMAS_TEMPO).df()
        df_q3 = con.execute(SQL_Q3_TECNOLOGIA).df()
        df_q4 = con.execute(SQL_Q4_ENGAJAMENTO).df()
    finally:
        con.close()

    resumo: dict[str, Any] = {}

    # ------------------------------------------------------------------
    # Q1: Correlação e Time-Lag (Artigos vs. Posts)
    # ------------------------------------------------------------------
    df_q1.to_csv(tables_dir / "q1_serie_mensal.csv", index=False, encoding="utf-8-sig")
    df_q1_inter = df_q1[(df_q1["total_artigos"] > 0) & (df_q1["total_posts"] > 0)].reset_index(drop=True)
    q1_stats: dict[str, Any] = {
        "meses_totais_serie": len(df_q1),
        "meses_intersecao": len(df_q1_inter),
    }

    if len(df_q1_inter) >= 3 and df_q1_inter["total_artigos"].nunique() > 1 and df_q1_inter["total_posts"].nunique() > 1:
        r_p, p_p = stats.pearsonr(df_q1_inter["total_artigos"], df_q1_inter["total_posts"])
        r_s, p_s = stats.spearmanr(df_q1_inter["total_artigos"], df_q1_inter["total_posts"])
        q1_stats["pearson_r_intersecao"] = round(float(r_p), 4)
        q1_stats["pearson_p_intersecao"] = float(p_p)
        q1_stats["spearman_rho_intersecao"] = round(float(r_s), 4)
        q1_stats["spearman_p_intersecao"] = float(p_s)

    lag_rows = []
    for lag in range(-3, 4):
        shifted = df_q1["total_posts"].shift(-lag)
        valid = pd.DataFrame({"art": df_q1["total_artigos"], "post": shifted}).dropna()
        valid_nz = valid[(valid["art"] > 0) | (valid["post"] > 0)]
        if len(valid_nz) >= 3 and valid_nz["art"].nunique() > 1 and valid_nz["post"].nunique() > 1:
            r_lag, p_lag = stats.pearsonr(valid_nz["art"], valid_nz["post"])
        else:
            r_lag, p_lag = np.nan, np.nan
        lag_rows.append({
            "lag_meses": lag,
            "pearson_r": round(float(r_lag), 4) if pd.notna(r_lag) else None,
            "p_value": float(p_lag) if pd.notna(p_lag) else None,
            "n_meses": len(valid_nz),
        })
    df_lags = pd.DataFrame(lag_rows)
    df_lags.to_csv(tables_dir / "q1_timelag_correlacao.csv", index=False, encoding="utf-8-sig")
    q1_stats["timelag"] = lag_rows
    resumo["q1_correlacao_timelag"] = q1_stats

    df_q1_plot = df_q1[(df_q1["total_artigos"] > 0) | (df_q1["total_posts"] > 0)]
    if not df_q1_plot.empty:
        fig, axes = plt.subplots(1, 2, figsize=(14, 4.5))
        ax1 = axes[0]
        ax1_twin = ax1.twinx()
        ax1.plot(df_q1_plot["ano_mes"], df_q1_plot["total_artigos"], marker="o", color="#1f77b4", label="Artigos")
        ax1_twin.plot(df_q1_plot["ano_mes"], df_q1_plot["total_posts"], marker="s", color="#d62728", linestyle="--", label="Posts")
        ax1.set_title("Q1: Volume Mensal — Artigos Científicos vs. Posts")
        ax1.set_xlabel("Ano-Mês")
        ax1.set_ylabel("Artigos Científicos", color="#1f77b4")
        ax1_twin.set_ylabel("Posts Conspiracionistas", color="#d62728")
        ax1.tick_params(axis="x", rotation=45)

        axes[1].bar(df_lags["lag_meses"].astype(str), df_lags["pearson_r"].fillna(0), color="#4c72b0")
        axes[1].axhline(0, color="black", linewidth=0.8)
        axes[1].set_title("Q1: Cross-Correlation (Artigos[t] vs. Posts[t + lag])")
        axes[1].set_xlabel("Defasagem em meses (lag > 0: posts após artigos)")
        axes[1].set_ylabel("Correlação de Pearson (r)")
        plt.tight_layout()
        fig.savefig(figures_dir / "q1_correlacao_timelag.png", dpi=150)
        plt.close(fig)

    # ------------------------------------------------------------------
    # Q2: Persistência e Evolução Temática (t0, t+1, t+2, t+3)
    # ------------------------------------------------------------------
    df_q2 = df_q2.sort_values(["tema_macro", "indice_mes"]).reset_index(drop=True)
    for k in (0, 1, 2, 3):
        df_q2[f"posts_t_plus_{k}"] = df_q2.groupby("tema_macro")["qtd_posts"].shift(-k)

    temas_art = set(df_q2.loc[df_q2["qtd_artigos"] > 0, "tema_macro"])
    temas_post = set(df_q2.loc[df_q2["qtd_posts"] > 0, "tema_macro"])
    temas_compartilhados = sorted(temas_art & temas_post)

    persistencia_rows = []
    for tema in temas_compartilhados:
        sub = df_q2[df_q2["tema_macro"] == tema]
        limiar = sub["qtd_artigos"].mean() + sub["qtd_artigos"].std()
        picos = sub[sub["qtd_artigos"] >= max(limiar, 1)]
        persistencia_rows.append({
            "tema_macro": tema,
            "total_artigos": int(sub["qtd_artigos"].sum()),
            "total_posts": int(sub["qtd_posts"].sum()),
            "meses_pico_artigos": int(len(picos)),
            "media_posts_base": round(float(sub["qtd_posts"].mean()), 2),
            "media_posts_t0": round(float(picos["posts_t_plus_0"].mean()), 2) if not picos.empty else None,
            "media_posts_t1": round(float(picos["posts_t_plus_1"].mean()), 2) if not picos.empty else None,
            "media_posts_t2": round(float(picos["posts_t_plus_2"].mean()), 2) if not picos.empty else None,
            "media_posts_t3": round(float(picos["posts_t_plus_3"].mean()), 2) if not picos.empty else None,
        })
    df_persistencia = pd.DataFrame(persistencia_rows)
    df_persistencia.to_csv(tables_dir / "q2_persistencia_tematica.csv", index=False, encoding="utf-8-sig")
    resumo["q2_persistencia_tematica"] = persistencia_rows

    top_temas = (
        df_q2.groupby("tema_macro")["qtd_posts"].sum().sort_values(ascending=False).head(5).index.tolist()
    )
    df_q2_plot = df_q2[df_q2["tema_macro"].isin(top_temas) & (df_q2["qtd_posts"] > 0)]
    if not df_q2_plot.empty:
        fig, ax = plt.subplots(figsize=(12, 5))
        sns.lineplot(data=df_q2_plot, x="ano_mes", y="qtd_posts", hue="tema_macro", marker="o", ax=ax)
        ax.set_title("Q2: Evolução Mensal de Conspirações por Tema Macro (Top 5)")
        ax.set_xlabel("Ano-Mês")
        ax.set_ylabel("Quantidade de Posts")
        ax.tick_params(axis="x", rotation=45)
        ax.legend(title="Tema Macro", bbox_to_anchor=(1.02, 1), loc="upper left")
        plt.tight_layout()
        fig.savefig(figures_dir / "q2_evolucao_tematica.png", dpi=150)
        plt.close(fig)

    # ------------------------------------------------------------------
    # Q3: Desproporção por Fabricante / Plataforma (Bridge Tables)
    # ------------------------------------------------------------------
    df_q3.to_csv(tables_dir / "q3_desproporcao_fabricante.csv", index=False, encoding="utf-8-sig")
    df_q3_plat = df_q3.groupby("plataforma", as_index=False)[["posts_ponderados", "artigos_ponderados"]].sum()
    df_q3_plat["pct_posts"] = 100.0 * df_q3_plat["posts_ponderados"] / max(df_q3_plat["posts_ponderados"].sum(), 1e-9)
    df_q3_plat["pct_artigos"] = 100.0 * df_q3_plat["artigos_ponderados"] / max(df_q3_plat["artigos_ponderados"].sum(), 1e-9)
    df_q3_plat["razao_desproporcao"] = df_q3_plat["pct_posts"] / df_q3_plat["pct_artigos"].replace(0, np.nan)
    df_q3_plat.round(4).to_csv(tables_dir / "q3_desproporcao_plataforma.csv", index=False, encoding="utf-8-sig")

    q3_info: dict[str, Any] = {"plataformas": df_q3_plat.round(3).to_dict(orient="records")}
    if len(df_q3_plat) >= 2 and df_q3_plat["posts_ponderados"].sum() > 0 and df_q3_plat["artigos_ponderados"].sum() > 0:
        chi2, p_chi2, dof, _ = stats.chi2_contingency(df_q3_plat[["posts_ponderados", "artigos_ponderados"]].values)
        q3_info["chi2"] = round(float(chi2), 3)
        q3_info["dof"] = int(dof)
        q3_info["p_value"] = float(p_chi2)
    resumo["q3_desproporcao_tecnologia"] = q3_info

    if not df_q3_plat.empty:
        df_q3_melt = df_q3_plat.melt(
            id_vars="plataforma",
            value_vars=["pct_posts", "pct_artigos"],
            var_name="fonte",
            value_name="percentual",
        )
        df_q3_melt["fonte"] = df_q3_melt["fonte"].map({
            "pct_posts": "Posts Conspiracionistas",
            "pct_artigos": "Artigos Científicos",
        })
        fig, ax = plt.subplots(figsize=(9, 4.5))
        sns.barplot(data=df_q3_melt, x="plataforma", y="percentual", hue="fonte", ax=ax)
        ax.set_title("Q3: Proporção de Menções por Plataforma Tecnológica (Ponderada)")
        ax.set_xlabel("Plataforma Tecnológica")
        ax.set_ylabel("Participação (%)")
        plt.tight_layout()
        fig.savefig(figures_dir / "q3_desproporcao_plataforma.png", dpi=150)
        plt.close(fig)

    # ------------------------------------------------------------------
    # Q4: Engajamento de Termos Técnicos vs. Genéricos
    # ------------------------------------------------------------------
    resumo_q4 = df_q4.groupby("grupo_vocabulario")["engagement_score"].agg(
        n_posts="count",
        media="mean",
        mediana="median",
        desvio_padrao="std",
        q75=lambda s: s.quantile(0.75),
        q90=lambda s: s.quantile(0.90),
    ).reset_index()
    resumo_q4.round(3).to_csv(tables_dir / "q4_engajamento_vocabulario.csv", index=False, encoding="utf-8-sig")

    q4_info: dict[str, Any] = {"grupos": resumo_q4.round(3).to_dict(orient="records")}
    g_tec = df_q4.loc[df_q4["grupo_vocabulario"] == "Técnico-Científico", "engagement_score"]
    g_gen = df_q4.loc[df_q4["grupo_vocabulario"] == "Genérico", "engagement_score"]
    if len(g_tec) > 0 and len(g_gen) > 0:
        u_stat, p_mwu = stats.mannwhitneyu(g_tec, g_gen, alternative="greater")
        t_stat, p_ttest = stats.ttest_ind(np.log1p(g_tec), np.log1p(g_gen), equal_var=False)
        q4_info["mann_whitney_u"] = float(u_stat)
        q4_info["mann_whitney_p"] = float(p_mwu)
        q4_info["welch_t_log1p"] = round(float(t_stat), 4)
        q4_info["welch_p_log1p"] = float(p_ttest)

        df_q4["log_engagement"] = np.log1p(df_q4["engagement_score"])
        fig, ax = plt.subplots(figsize=(8, 4.5))
        sns.boxplot(data=df_q4, x="grupo_vocabulario", y="log_engagement", hue="grupo_vocabulario", legend=False, ax=ax)
        ax.set_title("Q4: Engajamento (log1p) — Técnico-Científico vs. Genérico")
        ax.set_xlabel("Grupo de Vocabulário")
        ax.set_ylabel("log(1 + engagement_score)")
        plt.tight_layout()
        fig.savefig(figures_dir / "q4_engajamento_vocabulario.png", dpi=150)
        plt.close(fig)

    resumo["q4_engajamento_tecnico"] = q4_info
    return resumo


def main() -> None:
    parser = argparse.ArgumentParser(description="Executa as análises locais sobre o Data Mart DuckDB.")
    parser.add_argument("--db", type=Path, default=DUCKDB_PATH, help="Caminho do arquivo DuckDB.")
    parser.add_argument("--tables-dir", type=Path, default=OUTPUTS_DIR / "tables", help="Pasta das tabelas CSV.")
    parser.add_argument("--figures-dir", type=Path, default=OUTPUTS_DIR / "figures", help="Pasta dos gráficos PNG.")
    args = parser.parse_args()

    resumo = executar_analises(
        duckdb_path=args.db,
        tables_dir=args.tables_dir,
        figures_dir=args.figures_dir,
    )
    print(json.dumps(resumo, ensure_ascii=False, indent=2, default=str))


if __name__ == "__main__":
    main()
