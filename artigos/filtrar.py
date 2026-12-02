"""Extrai variáveis de pesquisa dos artigos tratados (vacinas, tecnologias, eficácia, tipo de estudo e eixo temático)."""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from config import ARTIGOS_FILTRADOS_CSV, ARTIGOS_STATS_JSON, ARTIGOS_TRATADOS_CSV, criar_pastas
from posts.filtrar import detectar_tecnologias, detectar_vacinas

EFFICACY_PCT_RE = re.compile(
    r"(?:efficacy|effectiveness|protection|efic[áa]cia)[^0-9.%]{0,35}(\d{1,2}(?:\.\d+)?|100(?:\.0+)?)\s*%",
    re.IGNORECASE,
)
GENERIC_PCT_RE = re.compile(r"(\d{2}(?:\.\d+)?)\s*%")

THEMATIC_RULES: list[tuple[str, re.Pattern[str]]] = [
    ("safety_adverse_events", re.compile(r"\b(?:safety|adverse\s+event|vaers|anaphylaxis|thrombocytopenia|myocarditis|reactogenicity|side\s+effect)\b", re.IGNORECASE)),
    ("efficacy_immunogenicity", re.compile(r"\b(?:efficacy|effectiveness|immunogenicity|neutralizing\s+antibod|protection|phase\s*3|booster)\b", re.IGNORECASE)),
    ("variants", re.compile(r"\b(?:variant|delta|alpha|beta|gamma|omicron|b\.1\.617|b\.1\.1\.7|waning\s+immunity|escape)\b", re.IGNORECASE)),
    ("hesitancy_misinformation", re.compile(r"\b(?:hesitancy|misinformation|conspiracy|rumor|social\s+media|anti-?vax)\b", re.IGNORECASE)),
]


def _extrair_eficacia(raw_value: Any, title: str, abstract: str) -> float | None:
    if raw_value is not None and not (isinstance(raw_value, float) and pd.isna(raw_value)):
        cleaned = str(raw_value).replace("%", "").replace(",", ".").strip()
        if cleaned and cleaned.lower() != "nan":
            try:
                val = float(cleaned)
                if 0.0 <= val <= 100.0:
                    return round(val, 2)
            except ValueError:
                pass

    combined = f"{title} {abstract}"
    match = EFFICACY_PCT_RE.search(combined)
    if match:
        val = float(match.group(1))
        if 0.0 <= val <= 100.0:
            return round(val, 2)

    if "efficacy" in combined.lower() or "effectiveness" in combined.lower():
        generic = GENERIC_PCT_RE.search(combined)
        if generic:
            val = float(generic.group(1))
            if 0.0 <= val <= 100.0:
                return round(val, 2)
    return None


def _inferir_eixo_tematico(raw_value: Any, title: str, abstract: str, keywords: str) -> str:
    if raw_value is not None and pd.notna(raw_value) and str(raw_value).strip() and str(raw_value).lower() != "nan":
        return str(raw_value).strip()[:120]
    combined = f"{title} {abstract} {keywords}"
    for axis, pattern in THEMATIC_RULES:
        if pattern.search(combined):
            return axis
    return "general_vaccine_research"


def _inferir_tipo_estudo(raw_value: Any, title: str, abstract: str) -> str:
    if raw_value is not None and pd.notna(raw_value) and str(raw_value).strip() and str(raw_value).lower() != "nan":
        val = str(raw_value).strip()[:120]
        if val.lower() != "article":
            return val
    combined = f"{title} {abstract}".lower()
    if any(k in combined for k in ("randomized", "phase 3", "phase iii", "placebo-controlled", "clinical trial")):
        return "clinical_trial"
    if any(k in combined for k in ("meta-analysis", "systematic review")):
        return "meta_analysis"
    if any(k in combined for k in ("cohort", "nationwide", "real-world", "vaers", "observational", "retrospective")):
        return "observational"
    if "review" in combined:
        return "review"
    return "scientific_article"


def _contar(serie: pd.Series, top: int | None = None) -> dict[str, int]:
    contagem = serie.dropna().astype(str).value_counts()
    if top:
        contagem = contagem.head(top)
    return {str(k): int(v) for k, v in contagem.items()}


def gerar_resumo(df: pd.DataFrame, input_csv: Path, output_csv: Path) -> dict[str, Any]:
    if df.empty:
        return {"arquivo_entrada": str(input_csv), "arquivo_saida": str(output_csv), "total_artigos": 0}

    rotulos_eixo = {
        "safety_adverse_events": "Segurança e efeitos adversos",
        "efficacy_immunogenicity": "Eficácia e imunogenicidade",
        "variants": "Variantes",
        "hesitancy_misinformation": "Hesitação vacinal e desinformação",
        "general_vaccine_research": "Pesquisa geral sobre vacinas",
    }
    rotulos_estudo = {
        "clinical_trial": "Ensaio clínico",
        "observational": "Estudo observacional",
        "meta_analysis": "Meta-análise",
        "review": "Revisão",
        "scientific_article": "Artigo científico",
    }

    vacinas = df["vaccine_mentioned"].dropna().astype(str).str.split("; ").explode()
    tecnologias = df["tecnologias_mencionadas"].dropna().astype(str).str.split("; ").explode()
    eficacia = df["efficacy_reported"].dropna()

    return {
        "arquivo_entrada": str(input_csv),
        "arquivo_saida": str(output_csv),
        "total_artigos": len(df),
        "artigos_com_vacina_identificada": int(df["vaccine_mentioned"].notna().sum()),
        "artigos_com_tecnologia_identificada": int(df["tecnologias_mencionadas"].notna().sum()),
        "artigos_com_eficacia_informada": int(len(eficacia)),
        "eficacia_media_informada": round(float(eficacia.mean()), 2) if len(eficacia) else None,
        "contagem_por_eixo_tematico": {rotulos_eixo.get(k, k): v for k, v in _contar(df["thematic_axis"]).items()},
        "contagem_por_tipo_estudo": {rotulos_estudo.get(k, k): v for k, v in _contar(df["study_type"]).items()},
        "contagem_por_vacina": _contar(vacinas),
        "contagem_por_tecnologia": _contar(tecnologias),
        "principais_periodicos": _contar(df["journal"], top=10),
        "contagem_anual": dict(sorted(_contar(df["publication_date"].astype(str).str[:4]).items())),
        "contagem_mensal": dict(sorted(_contar(df["publication_month"]).items())),
    }


def filtrar_artigos(
    input_csv: Path = ARTIGOS_TRATADOS_CSV,
    output_csv: Path = ARTIGOS_FILTRADOS_CSV,
    stats_json: Path = ARTIGOS_STATS_JSON,
) -> dict[str, Any]:
    """Lê os artigos tratados, extrai variáveis de pesquisa e salva o CSV filtrado e o resumo."""
    criar_pastas()
    if not input_csv.exists():
        raise FileNotFoundError(
            f"Arquivo de artigos tratados não encontrado: {input_csv}. "
            "Execute `python artigos/tratar.py` primeiro."
        )

    df = pd.read_csv(input_csv, low_memory=False)
    if df.empty:
        output_csv.parent.mkdir(parents=True, exist_ok=True)
        df.to_csv(output_csv, index=False, encoding="utf-8-sig")
        resumo = gerar_resumo(df, input_csv, output_csv)
        stats_json.write_text(json.dumps(resumo, ensure_ascii=False, indent=2), encoding="utf-8")
        return resumo

    vacinas_col: list[str | None] = []
    tecnologias_col: list[str | None] = []
    eficacia_col: list[float | None] = []
    estudo_col: list[str] = []
    eixo_col: list[str] = []

    for _, row in df.iterrows():
        title = str(row["title"]) if pd.notna(row.get("title")) else ""
        abstract = str(row["abstract"]) if pd.notna(row.get("abstract")) else ""
        keywords = str(row["keywords"]) if pd.notna(row.get("keywords")) else ""
        texto = f"{title} {abstract} {keywords}"

        raw_vac = row.get("vaccine_mentioned")
        if pd.notna(raw_vac) and str(raw_vac).strip() and str(raw_vac).lower() != "nan":
            lista_vac = [v.strip() for v in str(raw_vac).split(";") if v.strip()]
            vac_str = "; ".join(lista_vac)[:255]
        else:
            lista_vac = detectar_vacinas(texto)
            vac_str = "; ".join(lista_vac)[:255] if lista_vac else None

        lista_tec = detectar_tecnologias(texto, lista_vac)
        tec_str = "; ".join(lista_tec) if lista_tec else None

        vacinas_col.append(vac_str)
        tecnologias_col.append(tec_str)
        eficacia_col.append(_extrair_eficacia(row.get("efficacy_reported"), title, abstract))
        estudo_col.append(_inferir_tipo_estudo(row.get("study_type"), title, abstract))
        eixo_col.append(_inferir_eixo_tematico(row.get("thematic_axis"), title, abstract, keywords))

    df["vaccine_mentioned"] = vacinas_col
    df["tecnologias_mencionadas"] = tecnologias_col
    df["efficacy_reported"] = eficacia_col
    df["study_type"] = estudo_col
    df["thematic_axis"] = eixo_col

    output_csv.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(output_csv, index=False, encoding="utf-8-sig")

    resumo = gerar_resumo(df, input_csv, output_csv)
    stats_json.write_text(json.dumps(resumo, ensure_ascii=False, indent=2), encoding="utf-8")
    return resumo


def main() -> None:
    parser = argparse.ArgumentParser(description="Extrai variáveis de pesquisa dos artigos tratados.")
    parser.add_argument("--input", type=Path, default=ARTIGOS_TRATADOS_CSV, help="CSV tratado de artigos.")
    parser.add_argument("--output", type=Path, default=ARTIGOS_FILTRADOS_CSV, help="CSV filtrado de saída.")
    args = parser.parse_args()

    resumo = filtrar_artigos(input_csv=args.input, output_csv=args.output)
    print(json.dumps(resumo, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
