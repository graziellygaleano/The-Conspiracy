# Artigos sobre Vacinas vs. Conspirações no X

Trabalho de **Engenharia de Dados** da disciplina de Banco de Dados 2 (ADS — IFSP Jacareí).

## Sobre o trabalho

O projeto implementa um pipeline **ETL (Extração, Transformação e Carga)** integrando duas fontes em bancos de paradigmas distintos para correlacionar publicações científicas sobre vacinas contra COVID-19 e postagens conspiracionistas no X (antigo Twitter):

* **Posts (`MongoDB`):** filtra narrativas conspiratórias, remove sarcasmos e falsos positivos e armazena os documentos tratados.
* **Artigos (`MySQL`):** coleta metadados científicos via OpenAlex, padroniza colunas e armazena os registros estruturados.
* **Análise (`Pandas`):** cruza as duas bases por mês (`YYYY-MM`), calcula correlação de Pearson, termos frequentes e engajamento por categoria.

## Como executar

Para executar os testes automatizados locais:

```powershell
python -m pytest -q
```

Os testes usam dados sintéticos e simulam a resposta do OpenAlex. Os testes do
Data Mart requerem que a extensão nativa do DuckDB possa ser carregada no
ambiente Python.

Instale as dependências e crie o arquivo `.env` a partir do `.env.example`:

```powershell
pip install -r requirements.txt
Copy-Item .env.example .env
```

Para baixar os artigos científicos do OpenAlex no período dos tweets (`2020-12-01` a `2021-11-30`):

```powershell
python artigos/baixar_openalex.py
```

Execução local (usando os arquivos tratados e filtrados em `dados/tratados/`):

```powershell
python posts/tratar.py
python posts/filtrar.py

python artigos/tratar.py
python artigos/filtrar.py

python analise/correlacao.py
python analise/resumo.py
```

Execução completa com MongoDB e MySQL ativos:

```powershell
python posts/tratar.py
python posts/filtrar.py
python posts/enviar_mongo.py

python artigos/tratar.py
python artigos/filtrar.py
python artigos/enviar_mysql.py

python analise/correlacao.py --bancos
```

## Fluxo pelo Data Mart (carga e análise)

Depois de preparar os arquivos filtrados, use este fluxo para manter os bancos
secundários, atualizar o repositório primário e testar a análise local sobre a
exportação do DuckDB:

```powershell
python posts/enviar_mongo.py
python artigos/enviar_mysql.py --input dados/tratados/artigos_scopus_filtrados.csv
python artigos/enviar_mysql.py --input dados/tratados/artigos_filtrados.csv

python etl/load_datamart.py --inicio 2020-01-01 --fim 2022-12-31
python etl/exportar_analise_local.py --db .\the_conspiracy_dm.duckdb --output-dir .\outputs\warehouse_export
python etl/analisar_exportacao.py `
  --posts .\outputs\warehouse_export\posts_filtrados.json `
  --articles .\outputs\warehouse_export\artigos_filtrados.csv `
  --output-dir .\outputs\warehouse_analysis
python analise/graficos.py `
  --analise-dir .\outputs\warehouse_analysis `
  --output-dir .\outputs\warehouse_analysis\figures
python analise/analise_datamart.py `
  --db .\the_conspiracy_dm.duckdb `
  --tables-dir .\outputs\warehouse_star_analysis\tables `
  --figures-dir .\outputs\warehouse_star_analysis\figures
```

O carregador lê o MongoDB e o MySQL quando executado sem `--local`, monta as
tabelas dimensão, fato e ponte no DuckDB e preserva as linhas originais nas
tabelas `stg_posts` e `stg_artigos`. O exportador cria o JSON e o CSV usados
pela análise existente. Os resultados dessa análise ficam em
`outputs/warehouse_analysis/`.
Em paralelo, `analise/analise_datamart.py` calcula métricas diretamente das
tabelas fato/dimensão; seus resultados ficam em `outputs/warehouse_star_analysis/`.

Por padrão, o carregador e o fluxo acima limitam o Data Mart ao período de
2020-01-01 a 2022-12-31. Os bancos secundários mantêm os registros de origem;
esse recorte é aplicado ao repositório primário e às exportações.

Os dois arquivos de artigos são enviados em chamadas separadas; o MySQL faz
upsert por DOI. Assim, repetir a carga atualiza os registros já conhecidos e
mantém os conjuntos Scopus e OpenAlex no mesmo repositório relacional.
