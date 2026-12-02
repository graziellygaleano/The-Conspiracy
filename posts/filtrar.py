"""Filtra posts conspiracionistas e extrai variáveis de pesquisa (vacinas, tecnologias, termos técnicos e engajamento)."""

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

from config import POSTS_FILTRADOS_JSON, POSTS_STATS_JSON, POSTS_TRATADOS_CSV, criar_pastas

# Categorias de narrativas conspiracionistas
CONSPIRACY_PATTERNS: dict[str, re.Pattern[str]] = {
    "5g_microchip": re.compile(
        r"(?:"
        r"\b5g\b"
        r"|\bmicro-?chip(?:ped|ping|s)?\b"
        r"|\bnano-?chip(?:s)?\b"
        r"|\brfid\b"
        r"|\bmark\s+of\s+the\s+beast\b"
        r"|\b666\b"
        r"|\btracking\s+(?:chip|device|implant|humans|us|people)\b"
        r"|\bbiometric\s+id\s+(?:chip|implant)\b"
        r")",
        re.IGNORECASE,
    ),
    "graphene_toxins": re.compile(
        r"(?:"
        r"\bgraphene(?:\s+oxide)?\b"
        r"|\bóxido\s+de\s+grafeno\b"
        r"|\bluciferase\b"
        r"|\bkill\s*shot\b"
        r"|\bclot\s*shot\b"
        r"|\bpoison\s+(?:shot|jab|vaccine|vaxx)\b"
        r"|\b(?:vaccine|jab|shot)\s+(?:is\s+)?(?:a\s+)?(?:poison|toxic|deadly\s+toxin)\b"
        r"|\btoxic\s+(?:mrna|vaccine|jab|shot|ingredients?)\b"
        r")",
        re.IGNORECASE,
    ),
    "bioweapon_depopulation": re.compile(
        r"(?:"
        r"\bbio-?weapon\b"
        r"|\bplandemic\b"
        r"|\bscamdemic\d*\b"
        r"|\bshamdemic\b"
        r"|\bcondemic\b"
        r"|\bdepopulat(?:e|ion|ing)\b"
        r"|\beugenics\b"
        r"|\bvaccine\s*genocide\b"
        r"|\bglobal\s+genocide\b"
        r"|\bexterminat(?:e|ing|ion)\s+(?:people|humanity|population)\b"
        r"|\bcrimes?\s*against\s*humanity\b"
        r"|\bnuremberg\s*(?:2|code|trials?)?\b"
        r")",
        re.IGNORECASE,
    ),
    "dna_transhumanism": re.compile(
        r"(?:"
        r"(?:alter|change|modify|modifies|modifying|rewrite|rewrites|edit|edits|manipulat\w+)\s+"
        r"(?:your\s+|our\s+|human\s+)?dna\b"
        r"|\bdna\s+(?:altering|modification|manipulation)\b"
        r"|\btranshuman(?:ism|ist)?\b"
        r"|\bgene\s+therapy\s+experiment\b"
        r"|\bhuman\s+guinea\s+pigs?\b"
        r")",
        re.IGNORECASE,
    ),
    "magnet_shedding_fertility": re.compile(
        r"(?:"
        r"#?magnet(?:challenge|gate)\b"
        r"|\bmagnetic\s*(?:vaccine|arm|shoulder|vaccinated|effect)\b"
        r"|\b(?:vaccine|vaccinated|spike\s+protein)\s+shedding\b"
        r"|\bshedding\s+(?:spike|to\s+unvaccinated|on\s+unvaccinated)\b"
        r"|\b(?:female\s+)?steriliz(?:ation|e\s+(?:women|population|us|humans))\b"
        r"|\b(?:make|makes|causes?)\s+(?:you\s+|women\s+)?infertil(?:e|ity)\b"
        r"|\bvaids\b"
        r")",
        re.IGNORECASE,
    ),
    "elites_nwo_agenda": re.compile(
        r"(?:"
        r"\bnew\s+world\s+order\b"
        r"|\bnwo\b"
        r"|\bgreat\s+reset\b"
        r"|\billuminati\b"
        r"|\bdeep\s+state\b"
        r"|\b(?:bill\s+gates|george\s+soros|klaus\s+schwab|rothschild|rockefeller)\b"
        r".{0,80}"
        r"\b(?:evil|control|agenda|microchip|dna|depopulat|eugenics|kill|plot|reset|beast|tyranny|plandemic|genocide)\b"
        r"|\b(?:evil|control|agenda|microchip|dna|depopulat|eugenics|kill|plot|reset|beast|tyranny|plandemic|genocide)\b"
        r".{0,80}"
        r"\b(?:bill\s+gates|george\s+soros|klaus\s+schwab|rothschild|rockefeller)\b"
        r")",
        re.IGNORECASE,
    ),
}

# Falsos positivos científicos, expressões idiomáticas ou spam
FALSE_POSITIVE_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"\bshedding\s+tears\b", re.IGNORECASE),
    re.compile(r"\bsheds?\s+(?:more\s+)?light\b", re.IGNORECASE),
    re.compile(r"\bdesign\s+and\s+analysis\s+of\s+shedding\s+studies\b", re.IGNORECASE),
    re.compile(r"\bgraphene\s+hydrogels?\s+can\s+help\b", re.IGNORECASE),
    re.compile(r"\bcancer\s+vaccines?\b", re.IGNORECASE),
    re.compile(r"\b(?:buy\s+now|shop\s+now|order\s+now|\brs\s*\d+|earphone)\b", re.IGNORECASE),
]

# Sarcasmo óbvio, humor pró-vacina e checagem de fatos
SARCASM_OR_DEBUNK_PATTERNS: list[re.Pattern[str]] = [
    re.compile(r"\b(?:zombie|haven't turned|no 5g chip|cell phone reception|burp|galaxy|kidding|joke)\b", re.IGNORECASE),
    re.compile(r"(?:^|\s)/s(?:\s|$)", re.IGNORECASE),
    re.compile(r"\b(?:just\s+kidding|jk|sarcasm|sarcastic)\b", re.IGNORECASE),
    re.compile(
        r"\b(?:got|had|received)\s+(?:my\s+)?(?:first|second|1st|2nd|covid|pfizer|moderna|az|astrazeneca)?\s*"
        r"(?:vaccine|shot|dose|jab)\b.{0,80}\b(?:5g|microchip|chip|magnet|zombie|bill\s+gates|wifi|bluetooth|signal)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:5g\s+(?:service|signal|reception|tower|wifi|hotspot|enabled|vibrations)|"
        r"fully\s+microchipped|double-?micro-?chipped|no\s+microchip|"
        r"not\s+a\s+5g|haven['’]t\s+turned\s+into|software\s+update|"
        r"beep\s+boop|u2\s+album|happiest.{0,25}microchipped|grateful.{0,25}microchip|"
        r"control\s+my\s+genes|feeling\s+invincible|searching\s+for\s+a\s+magnet|"
        r"donuts\s+remove\s+vaccine\s+toxins)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:does\s+not|doesn['’]t|won['’]t|cannot|can['’]t)\s+(?:alter|change|modify|contain)\b",
        re.IGNORECASE,
    ),
    re.compile(
        r"\b(?:debunk\w*|fact[\s-]*check\w*|conspiracy\s+theor(?:y|ies|ist|ists)|"
        r"misinformation|disinformation|tinfoil\s+hat|anyone\s+worried.{0,30}microchip)\b",
        re.IGNORECASE,
    ),
    re.compile(r"(?:😂|🤣|😆|😅|😜)"),
]

VACCINE_BRAND_PATTERNS: dict[str, re.Pattern[str]] = {
    "Pfizer/BioNTech": re.compile(r"\b(?:pfizer|biontech|bnt162b2|comirnaty)\b", re.IGNORECASE),
    "Moderna": re.compile(r"\b(?:moderna|mrna-?1273|spikevax)\b", re.IGNORECASE),
    "AstraZeneca": re.compile(r"\b(?:astrazeneca|oxford\s*vaccine|chadox1|vaxzevria|covishield)\b", re.IGNORECASE),
    "Janssen": re.compile(r"\b(?:janssen|johnson\s*(?:&|and)\s*johnson|j&j|ad26)\b", re.IGNORECASE),
    "Sputnik V": re.compile(r"\b(?:sputnik\s*v?|gam-?covid-?vac)\b", re.IGNORECASE),
    "Sinovac": re.compile(r"\b(?:sinovac|coronavac)\b", re.IGNORECASE),
    "Sinopharm": re.compile(r"\b(?:sinopharm)\b", re.IGNORECASE),
    "Covaxin": re.compile(r"\b(?:covaxin|bbv152)\b", re.IGNORECASE),
}

TECNOLOGIA_POR_VACINA: dict[str, str] = {
    "Pfizer/BioNTech": "mRNA",
    "Moderna": "mRNA",
    "AstraZeneca": "Vetor viral",
    "Janssen": "Vetor viral",
    "Sputnik V": "Vetor viral",
    "Sinovac": "Vírus inativado",
    "Sinopharm": "Vírus inativado",
    "Covaxin": "Vírus inativado",
}

TECNOLOGIA_PATTERNS: dict[str, re.Pattern[str]] = {
    "mRNA": re.compile(r"\bm-?rna\b|\bmessenger\s+rna\b|\blipid\s+nanoparticles?\b|\blnp\b", re.IGNORECASE),
    "Vetor viral": re.compile(r"\badenovir(?:us|al)\b|\bviral\s+vector\b|\bvector\s+vaccines?\b", re.IGNORECASE),
    "Vírus inativado": re.compile(r"\binactivated\b|\bwhole[-\s]virion\b", re.IGNORECASE),
}

TERMOS_TECNICOS: dict[str, re.Pattern[str]] = {
    "mrna": re.compile(r"\bm-?rna\b|\bmessenger\s+rna\b", re.IGNORECASE),
    "spike": re.compile(r"\bspike(?:\s+protein)?\b", re.IGNORECASE),
    "patente": re.compile(r"\bpatent(?:s|ed)?\b", re.IGNORECASE),
    "nanoparticula_lipidica": re.compile(r"\blipid\s+nanoparticles?\b|\blnp\b", re.IGNORECASE),
    "vetor_adenovirus": re.compile(r"\badenovir(?:us|al)\b|\bviral\s+vector\b", re.IGNORECASE),
    "anticorpos": re.compile(r"\bantibod(?:y|ies)\b", re.IGNORECASE),
    "ensaio_clinico": re.compile(r"\bclinical\s+trials?\b|\bphase\s*(?:1|2|3|i{1,3})\b|\bplacebo\b", re.IGNORECASE),
    "vaers": re.compile(r"\bvaers\b", re.IGNORECASE),
}


def detectar_vacinas(text: str) -> list[str]:
    """Identifica fabricantes/vacinas de COVID-19 mencionadas no texto."""
    return [brand for brand, pattern in VACCINE_BRAND_PATTERNS.items() if pattern.search(text or "")]


def detectar_tecnologias(text: str, vacinas: list[str] | None = None) -> list[str]:
    """Identifica tecnologias de vacina citadas (por fabricante ou por termo) no texto."""
    tecnologias: list[str] = []
    for vacina in vacinas or []:
        tec = TECNOLOGIA_POR_VACINA.get(vacina)
        if tec and tec not in tecnologias:
            tecnologias.append(tec)
    for nome, pattern in TECNOLOGIA_PATTERNS.items():
        if nome not in tecnologias and pattern.search(text or ""):
            tecnologias.append(nome)
    return tecnologias


def detectar_termos_tecnicos(text: str) -> list[str]:
    """Lista os termos técnico-científicos presentes no texto."""
    return [nome for nome, pattern in TERMOS_TECNICOS.items() if pattern.search(text or "")]


def classificar_post(text: str) -> tuple[list[str], list[str]]:
    categories: list[str] = []
    matched_terms: list[str] = []
    for category, pattern in CONSPIRACY_PATTERNS.items():
        matches = pattern.findall(text)
        if matches:
            categories.append(category)
            for match in matches:
                term = match.strip().lower() if isinstance(match, str) else " ".join(match).strip().lower()
                if term and term not in matched_terms:
                    matched_terms.append(term)
    return categories, matched_terms


def eh_falso_positivo(text: str) -> bool:
    return any(pattern.search(text) for pattern in FALSE_POSITIVE_PATTERNS)


def eh_sarcasmo_ou_desmentido(text: str) -> bool:
    return any(pattern.search(text) for pattern in SARCASM_OR_DEBUNK_PATTERNS)


def _carregar_hashtags(raw: Any) -> list[str]:
    if isinstance(raw, list):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, list):
                return parsed
        except json.JSONDecodeError:
            pass
    return []


def filtrar_posts(
    input_csv: Path = POSTS_TRATADOS_CSV,
    output_json: Path = POSTS_FILTRADOS_JSON,
    stats_json: Path = POSTS_STATS_JSON,
    chunksize: int = 50_000,
) -> dict[str, Any]:
    """Aplica filtros conspiratórios e extrai variáveis de pesquisa a partir dos posts tratados."""
    criar_pastas()
    if not input_csv.exists():
        raise FileNotFoundError(
            f"Arquivo de posts tratados não encontrado: {input_csv}. "
            "Execute `python posts/tratar.py` primeiro."
        )

    total_tratados = 0
    candidatos = 0
    falsos_positivos = 0
    sarcasmos = 0
    kept_frames: list[pd.DataFrame] = []

    category_counter: Counter[str] = Counter()
    weekly_counter: Counter[str] = Counter()
    raw_weekly_counter: Counter[str] = Counter()

    for chunk in pd.read_csv(
        input_csv,
        dtype={"tweet_id": "string", "text": "string", "clean_text": "string", "date_day": "string", "year_month": "string"},
        chunksize=chunksize,
        low_memory=False,
    ):
        total_tratados += len(chunk)
        semanas_brutas = pd.to_datetime(chunk["date_day"], errors="coerce").dt.to_period("W-SUN").dt.start_time.dt.strftime("%Y-%m-%d")
        raw_weekly_counter.update(semanas_brutas.dropna().tolist())
        chunk["text"] = chunk["text"].fillna("").astype(str)

        classifications = chunk["text"].map(classificar_post)
        chunk["conspiracy_categories"] = [item[0] for item in classifications]
        chunk["matched_keywords"] = [item[1] for item in classifications]

        cand = chunk[chunk["conspiracy_categories"].map(len) > 0].copy()
        if cand.empty:
            continue
        candidatos += len(cand)

        fp_mask = cand["text"].map(eh_falso_positivo)
        falsos_positivos += int(fp_mask.sum())
        cand = cand[~fp_mask].copy()
        if cand.empty:
            continue

        sarcasm_mask = cand["text"].map(eh_sarcasmo_ou_desmentido)
        sarcasmos += int(sarcasm_mask.sum())
        filtered = cand[~sarcasm_mask].copy()
        if filtered.empty:
            continue

        filtered["primary_category"] = filtered["conspiracy_categories"].map(lambda cats: cats[0])
        filtered["vaccines_mentioned"] = filtered["text"].map(detectar_vacinas)
        filtered["tecnologias_mencionadas"] = [
            detectar_tecnologias(t, v) for t, v in zip(filtered["text"], filtered["vaccines_mentioned"])
        ]
        filtered["termos_tecnicos"] = filtered["text"].map(detectar_termos_tecnicos)
        filtered["usa_termo_tecnico"] = filtered["termos_tecnicos"].map(len) > 0
        filtered["hashtags"] = filtered["hashtags"].map(_carregar_hashtags)
        filtered["total_engagement"] = filtered["retweets"].astype(int) + filtered["favorites"].astype(int)
        filtered["engagement_score"] = filtered["retweets"].astype(int) * 2 + filtered["favorites"].astype(int)
        filtered["user_location"] = filtered["user_location"].fillna("").astype(str)
        filtered["clean_text"] = filtered["clean_text"].fillna("").astype(str)

        for cats in filtered["conspiracy_categories"]:
            category_counter.update(cats)
        semanas_filt = pd.to_datetime(filtered["date_day"], errors="coerce").dt.to_period("W-SUN").dt.start_time.dt.strftime("%Y-%m-%d")
        weekly_counter.update(semanas_filt.dropna().tolist())

        kept_frames.append(
            filtered[
                [
                    "tweet_id", "published_at", "date_day", "year_month",
                    "user_name", "user_location", "user_followers", "user_verified",
                    "text", "clean_text", "hashtags", "conspiracy_categories",
                    "primary_category", "matched_keywords", "vaccines_mentioned",
                    "tecnologias_mencionadas", "termos_tecnicos", "usa_termo_tecnico",
                    "retweets", "favorites", "total_engagement", "engagement_score", "source",
                ]
            ]
        )

    if kept_frames:
        result_df = pd.concat(kept_frames, ignore_index=True).sort_values("published_at").reset_index(drop=True)
        records = result_df.to_dict(orient="records")
    else:
        records = []

    output_json.parent.mkdir(parents=True, exist_ok=True)
    output_json.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")

    rotulos_cat = {
        "5g_microchip": "5G / Microchip",
        "bioweapon_depopulation": "Arma biológica / Depopulação",
        "graphene_toxins": "Grafeno / Toxinas",
        "elites_nwo_agenda": "Elites / Nova Ordem Mundial",
        "dna_transhumanism": "Alteração de DNA / Transumanismo",
        "magnet_shedding_fertility": "Magnetismo / Infertilidade",
    }
    stats: dict[str, Any] = {
        "arquivo_entrada": str(input_csv),
        "arquivo_saida": str(output_json),
        "total_posts_tratados": total_tratados,
        "posts_candidatos_conspiracao": candidatos,
        "falsos_positivos_removidos": falsos_positivos,
        "sarcasmos_ou_desmentidos_removidos": sarcasmos,
        "total_posts_conspiracionistas": len(records),
        "posts_com_termos_tecnicos": sum(1 for r in records if r["usa_termo_tecnico"]),
        "contagem_por_categoria": {rotulos_cat.get(k, k): v for k, v in category_counter.most_common()},
        "contagem_semanal": dict(sorted(weekly_counter.items())),
        "contagem_semanal_bruta": dict(sorted(raw_weekly_counter.items())),
    }
    stats_json.write_text(json.dumps(stats, ensure_ascii=False, indent=2), encoding="utf-8")
    return stats


def main() -> None:
    parser = argparse.ArgumentParser(description="Filtra posts conspiracionistas e extrai variáveis de pesquisa.")
    parser.add_argument("--input", type=Path, default=POSTS_TRATADOS_CSV, help="CSV tratado de posts.")
    parser.add_argument("--output", type=Path, default=POSTS_FILTRADOS_JSON, help="JSON filtrado de saída.")
    args = parser.parse_args()

    stats = filtrar_posts(input_csv=args.input, output_json=args.output)
    print(json.dumps(stats, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
