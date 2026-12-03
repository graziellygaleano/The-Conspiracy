# Artigos sobre Vacinas vs. Conspirações no X

Trabalho de **Engenharia de Dados** da disciplina de Banco de Dados 2 (ADS — IFSP Jacareí).

## Sobre o trabalho

O projeto implementa um pipeline **ETL (Extração, Transformação e Carga)** integrando duas fontes em bancos de paradigmas distintos e consolidando os dados em um **Data Mart dimensional (DuckDB)** para correlacionar publicações científicas sobre vacinas contra COVID-19 e postagens conspiracionistas no X (antigo Twitter):

* **Posts (`MongoDB`):** filtra narrativas conspiratórias, remove sarcasmos e falsos positivos e armazena os documentos tratados.
* **Artigos (`MySQL`):** coleta metadados científicos via OpenAlex, padroniza colunas e armazena os registros estruturados.
* **Data Mart (`DuckDB`):** modela tabelas Dimensão (`dim_tempo`, `dim_tema`, `dim_tecnologia`), Fato (`fato_posts`, `fato_artigos`) e Ponte (`ponte_post_tecnologia`, `ponte_artigo_tecnologia`).
* **Análise e Gráficos (`SQL + SciPy + Matplotlib`):** consulta o Data Mart via SQL para gerar análises semanais (*time-lag*), desproporção por tecnologia/fabricante, engajamento de termos técnicos e mapa de calor.

## Como executar

```powershell
python posts/tratar.py
python posts/filtrar.py
python posts/enviar_mongo.py --replace

python artigos/tratar.py
python artigos/filtrar.py
python artigos/enviar_mysql.py

python etl/load_datamart.py --inicio 2020-12-01 --fim 2021-11-30
python analise/correlacao.py
python analise/graficos.py
```


