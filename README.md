# Artigos sobre Vacinas vs. Conspirações no X

Trabalho de **Engenharia de Dados** da disciplina de Banco de Dados 2 (ADS — IFSP Jacareí).

## Sobre o trabalho

O projeto implementa um pipeline **ETL (Extração, Transformação e Carga)** integrando duas fontes em bancos de paradigmas distintos para correlacionar publicações científicas sobre vacinas contra COVID-19 e postagens conspiracionistas no X (antigo Twitter):

* **Posts (`MongoDB`):** filtra narrativas conspiratórias, remove sarcasmos e falsos positivos e armazena os documentos tratados.
* **Artigos (`MySQL`):** coleta metadados científicos via OpenAlex, padroniza colunas e armazena os registros estruturados.
* **Análise (`Pandas`):** cruza as duas bases por mês (`YYYY-MM`), calcula correlação de Pearson, termos frequentes e engajamento por categoria.

## Como executar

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
