"""Gera gráficos (.png) a partir das tabelas de análise em outputs/analise/."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import OUTPUTS_DIR, criar_pastas

ANALISE_DIR = OUTPUTS_DIR / "analise"
GRAFICOS_DIR = OUTPUTS_DIR / "graficos"

COR_ARTIGOS = "#2563EB"
COR_POSTS = "#DC2626"
COR_DESTAQUE = "#0F766E"
COR_NEUTRA = "#64748B"

ROTULOS_CATEGORIAS: dict[str, str] = {
    "5g_microchip": "5G / Microchip",
    "bioweapon_depopulation": "Arma biológica / Despopulação",
    "graphene_toxins": "Grafeno / Toxinas",
    "elites_nwo_agenda": "Elites / Nova Ordem Mundial",
    "dna_transhumanism": "Alteração de DNA / Transumanismo",
    "magnet_shedding_fertility": "Magnetismo / Infertilidade",
}


def _traduzir_categoria(nome: str) -> str:
    return ROTULOS_CATEGORIAS.get(str(nome), str(nome))


def _estilo_base() -> None:
    plt.rcParams.update({
        "figure.facecolor": "white",
        "axes.facecolor": "white",
        "axes.edgecolor": "#CBD5E1",
        "axes.grid": True,
        "grid.color": "#E2E8F0",
        "grid.linestyle": "--",
        "grid.alpha": 0.7,
        "font.size": 10,
    })


def grafico_serie_temporal(analise_dir: Path, saida_dir: Path) -> Path:
    weekly = pd.read_csv(analise_dir / "weekly.csv")
    corr = pd.read_csv(analise_dir / "correlation.csv").iloc[0]

    fig, ax1 = plt.subplots(figsize=(11, 5))
    x = list(range(len(weekly)))
    semanas = weekly["week_start"].astype(str).tolist()

    l1 = ax1.plot(x, weekly["article_count"], color=COR_ARTIGOS, marker="o", markersize=4, linewidth=2, label="Artigos científicos (OpenAlex)")
    ax1.set_ylabel("Artigos por Semana", color=COR_ARTIGOS, fontweight="bold")
    ax1.tick_params(axis="y", labelcolor=COR_ARTIGOS)

    passo = max(1, len(semanas) // 12)
    ticks = list(range(0, len(semanas), passo))
    ax1.set_xticks(ticks)
    ax1.set_xticklabels([semanas[i] for i in ticks], rotation=35, ha="right")

    ax2 = ax1.twinx()
    ax2.grid(False)
    l2 = ax2.plot(x, weekly["post_count"], color=COR_POSTS, marker="s", markersize=4, linewidth=2, label="Posts conspiracionistas (X)")
    ax2.set_ylabel("Posts Conspiracionistas por Semana", color=COR_POSTS, fontweight="bold")
    ax2.tick_params(axis="y", labelcolor=COR_POSTS)

    linhas = l1 + l2
    labels = [l.get_label() for l in linhas]
    ax1.legend(linhas, labels, loc="upper left", frameon=True)

    r_val = corr["pearson_r"]
    p_val = corr["pearson_p"]
    ax1.set_title(
        f"Evolução Semanal: Artigos Científicos vs. Posts Conspiracionistas\n"
        f"(Pearson r = {r_val:.3f}, p = {p_val:.3f} | {int(corr['weeks'])} semanas)",
        pad=14,
        fontweight="bold",
    )

    destino = saida_dir / "1_serie_temporal.png"
    fig.tight_layout()
    fig.savefig(destino, dpi=150)
    plt.close(fig)
    return destino


def grafico_tecnologias(analise_dir: Path, saida_dir: Path) -> Path:
    df = pd.read_csv(analise_dir / "tecnologias_comparacao.csv")
    fig, ax = plt.subplots(figsize=(9, 5))

    x = list(range(len(df)))
    largura = 0.36
    b1 = ax.bar([i - largura / 2 for i in x], df["article_pct"], width=largura, color=COR_ARTIGOS, label="% nos Artigos Científicos")
    b2 = ax.bar([i + largura / 2 for i in x], df["post_pct"], width=largura, color=COR_POSTS, label="% nos Posts Conspiracionistas")

    for barra in b1:
        h = barra.get_height()
        ax.text(barra.get_x() + barra.get_width() / 2, h + 1.2, f"{h:.1f}%", ha="center", va="bottom", fontsize=9)
    for barra, razao in zip(b2, df["disproportion_ratio"]):
        h = barra.get_height()
        tag = f"{h:.1f}%\n({razao:.2f}x)" if pd.notna(razao) else f"{h:.1f}%"
        ax.text(barra.get_x() + barra.get_width() / 2, h + 1.2, tag, ha="center", va="bottom", fontsize=9, fontweight="bold", color=COR_POSTS)

    ax.set_xticks(x)
    ax.set_xticklabels(df["technology"], fontweight="bold")
    ax.set_ylabel("Participação (%)")
    ax.set_ylim(0, max(df["article_pct"].max(), df["post_pct"].max()) + 16)
    ax.legend(frameon=True)

    chi2 = df["chi2_stat"].iloc[0]
    p_val = df["chi2_p_value"].iloc[0]
    p_txt = "p < 0.0001" if p_val < 0.0001 else f"p = {p_val:.4f}"
    ax.set_title(
        f"Participação por Tecnologia de Vacina: Ciência vs. Conspirações\n"
        f"(Teste Qui-Quadrado: χ² = {chi2:.2f}, {p_txt})",
        pad=14,
        fontweight="bold",
    )

    destino = saida_dir / "2_tecnologias_comparacao.png"
    fig.tight_layout()
    fig.savefig(destino, dpi=150)
    plt.close(fig)
    return destino


def grafico_fabricantes(analise_dir: Path, saida_dir: Path) -> Path:
    df = pd.read_csv(analise_dir / "fabricantes_comparacao.csv").iloc[::-1].reset_index(drop=True)
    fig, ax = plt.subplots(figsize=(10, 5.5))

    y = list(range(len(df)))
    altura = 0.36
    b1 = ax.barh([i + altura / 2 for i in y], df["article_pct"], height=altura, color=COR_ARTIGOS, label="% nos Artigos Científicos")
    b2 = ax.barh([i - altura / 2 for i in y], df["post_pct"], height=altura, color=COR_POSTS, label="% nos Posts Conspiracionistas")

    for barra in b1:
        w = barra.get_width()
        ax.text(w + 0.8, barra.get_y() + barra.get_height() / 2, f"{w:.1f}%", va="center", fontsize=8.5)
    for barra, razao in zip(b2, df["disproportion_ratio"]):
        w = barra.get_width()
        tag = f"{w:.1f}% ({razao:.2f}x)" if pd.notna(razao) else f"{w:.1f}%"
        ax.text(w + 0.8, barra.get_y() + barra.get_height() / 2, tag, va="center", fontsize=8.5, fontweight="bold", color=COR_POSTS)

    ax.set_yticks(y)
    ax.set_yticklabels(df["vaccine"], fontweight="bold")
    ax.set_xlabel("Participação (%)")
    ax.set_xlim(0, max(df["article_pct"].max(), df["post_pct"].max()) + 16)
    ax.legend(loc="lower right", frameon=True)

    chi2 = df["chi2_stat"].iloc[0]
    p_val = df["chi2_p_value"].iloc[0]
    p_txt = "p < 0.0001" if p_val < 0.0001 else f"p = {p_val:.4f}"
    ax.set_title(
        f"Participação por Fabricante: Artigos Científicos vs. Posts Conspiracionistas\n"
        f"(Teste Qui-Quadrado: χ² = {chi2:.2f}, {p_txt})",
        pad=14,
        fontweight="bold",
    )

    destino = saida_dir / "3_fabricantes_comparacao.png"
    fig.tight_layout()
    fig.savefig(destino, dpi=150)
    plt.close(fig)
    return destino


def grafico_engajamento(analise_dir: Path, saida_dir: Path) -> Path:
    eng = pd.read_csv(analise_dir / "engajamento_termos_tecnicos.csv")
    cats = pd.read_csv(analise_dir / "category_engagement.csv").sort_values("mean_engagement", ascending=True)

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(12, 5))

    # Painel esquerdo: Com vs. Sem termos técnicos
    nomes = [
        "Com termos técnicos\n(mRNA, spike, VAERS...)" if g == "com_termo_tecnico" else "Teorias genéricas\n(sem termos técnicos)"
        for g in eng["grupo"]
    ]
    x = [0, 1]
    largura = 0.34
    b1 = ax1.bar([i - largura / 2 for i in x], eng["mean_total_engagement"], width=largura, color=COR_DESTAQUE, label="Interações médias (Retweets + Curtidas)")
    b2 = ax1.bar([i + largura / 2 for i in x], eng["mean_engagement_score"], width=largura, color=COR_POSTS, label="Pontuação média de engajamento")

    for barra in list(b1) + list(b2):
        h = barra.get_height()
        ax1.text(barra.get_x() + barra.get_width() / 2, h + 0.8, f"{h:.1f}", ha="center", va="bottom", fontsize=9, fontweight="bold")

    ax1.set_xticks(x)
    ax1.set_xticklabels(nomes, fontweight="bold")
    ax1.set_ylabel("Média por post")
    ax1.set_ylim(0, max(eng["mean_engagement_score"].max(), eng["mean_total_engagement"].max()) * 1.22)
    ax1.legend(frameon=True, fontsize=8.5)
    p_val = eng["mannwhitney_p"].iloc[0]
    ax1.set_title(f"Vocabulário Técnico vs. Genérico\n(Mann-Whitney p = {p_val:.4f})", fontweight="bold")

    # Painel direito: Engajamento médio por categoria conspiratória
    rotulos_cat = [_traduzir_categoria(c) for c in cats["category"]]
    b3 = ax2.barh(rotulos_cat, cats["mean_engagement"], color=COR_NEUTRA)
    for barra, qtd in zip(b3, cats["post_count"]):
        w = barra.get_width()
        ax2.text(w + 0.4, barra.get_y() + barra.get_height() / 2, f"{w:.1f} (n={int(qtd)})", va="center", fontsize=8.5)
    ax2.set_xlabel("Interações médias por post (Retweets + Curtidas)")
    ax2.set_xlim(0, cats["mean_engagement"].max() * 1.32 if len(cats) else 10)
    ax2.set_title("Engajamento Médio por Categoria", fontweight="bold")

    fig.suptitle("Engajamento em Posts Conspiracionistas", fontsize=13, fontweight="bold", y=1.01)
    destino = saida_dir / "4_engajamento_termos_tecnicos.png"
    fig.tight_layout()
    fig.savefig(destino, dpi=150, bbox_inches="tight")
    plt.close(fig)
    return destino


def grafico_mapa_calor(analise_dir: Path, saida_dir: Path) -> Path:
    import seaborn as sns

    mat_tec = pd.read_csv(analise_dir / "matriz_categoria_tecnologia.csv").set_index("category")
    mat_fab = pd.read_csv(analise_dir / "matriz_categoria_fabricante.csv").set_index("category")
    mat_tec.index = [_traduzir_categoria(c) for c in mat_tec.index]
    mat_fab.index = [_traduzir_categoria(c) for c in mat_fab.index]

    fig, (ax1, ax2) = plt.subplots(1, 2, figsize=(14, 5.5), gridspec_kw={"width_ratios": [1, 1.8]})

    sns.heatmap(
        mat_tec,
        annot=True,
        fmt="d",
        cmap="YlOrRd",
        linewidths=0.5,
        cbar_kws={"label": "Posts"},
        ax=ax1,
    )
    ax1.set_title("Teoria Conspiratória × Tecnologia", fontweight="bold", pad=10)
    ax1.set_xlabel("Tecnologia")
    ax1.set_ylabel("Categoria conspiratória")
    ax1.tick_params(axis="x", rotation=20)

    sns.heatmap(
        mat_fab,
        annot=True,
        fmt="d",
        cmap="YlOrRd",
        linewidths=0.5,
        cbar_kws={"label": "Posts"},
        ax=ax2,
    )
    ax2.set_title("Teoria Conspiratória × Fabricante", fontweight="bold", pad=10)
    ax2.set_xlabel("Fabricante")
    ax2.set_ylabel("")
    ax2.tick_params(axis="x", rotation=35)

    fig.suptitle("Mapa de Calor: Qual Teoria Conspiratória Gruda em Qual Tecnologia/Vacina", fontsize=13, fontweight="bold", y=1.01)
    destino = saida_dir / "5_mapa_calor_teorias.png"
    fig.tight_layout()
    fig.savefig(destino, dpi=150, bbox_inches="tight")
    plt.close(fig)
    return destino


def gerar_todos_graficos(analise_dir: Path = ANALISE_DIR, saida_dir: Path = GRAFICOS_DIR) -> list[Path]:
    criar_pastas()
    saida_dir.mkdir(parents=True, exist_ok=True)
    _estilo_base()
    return [
        grafico_serie_temporal(analise_dir, saida_dir),
        grafico_tecnologias(analise_dir, saida_dir),
        grafico_fabricantes(analise_dir, saida_dir),
        grafico_engajamento(analise_dir, saida_dir),
        grafico_mapa_calor(analise_dir, saida_dir),
    ]


def main() -> None:
    parser = argparse.ArgumentParser(description="Gera gráficos PNG das análises estatísticas.")
    parser.add_argument("--analise-dir", type=Path, default=ANALISE_DIR, help="Pasta com os CSVs da análise.")
    parser.add_argument("--output-dir", type=Path, default=GRAFICOS_DIR, help="Pasta de saída dos gráficos PNG.")
    args = parser.parse_args()

    arquivos = gerar_todos_graficos(args.analise_dir, args.output_dir)
    print("Gráficos gerados:")
    for arq in arquivos:
        print(f" - {arq}")


if __name__ == "__main__":
    main()
