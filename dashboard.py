"""Dashboard de visualização das licitações classificadas.

Consome a API do pipeline (app/api/main.py) via HTTP - não acessa o banco
direto, para manter o frontend desacoplado do backend.

Uso:
    uvicorn app.api.main:app --reload   # num terminal
    streamlit run dashboard.py          # em outro
"""
import os

import pandas as pd
import requests
import streamlit as st

API_BASE_URL = os.getenv("API_BASE_URL", "http://127.0.0.1:8000")
CACHE_TTL_SEGUNDOS = int(os.getenv("DASHBOARD_CACHE_TTL", "30"))

_COR_POR_RISCO = {
    "HIGH": "background-color: #f8d7da",
    "MEDIUM": "background-color: #fff3cd",
    "LOW": "background-color: #d4edda",
    "UNKNOWN": "background-color: #e2e3e5",
}

st.set_page_config(page_title="Classificador de Licitações Públicas", page_icon="🏛️", layout="wide")
st.title("🏛️ Classificador de Licitações Públicas")
st.caption("Licitações do PNCP coletadas e classificadas automaticamente por IA.")


@st.cache_data(ttl=CACHE_TTL_SEGUNDOS)
def carregar_contratacoes(limite: int) -> pd.DataFrame:
    resposta = requests.get(f"{API_BASE_URL}/contratacoes", params={"limite": limite}, timeout=15)
    resposta.raise_for_status()
    return pd.DataFrame(resposta.json())


with st.sidebar:
    st.header("⚙️ Executar coleta")
    dias = st.number_input("Dias para trás", min_value=1, max_value=30, value=1)

    sem_limite = st.checkbox("Sem limite de páginas", value=False, help="Coleta tudo do período - pode ser lento")
    max_paginas = None
    if not sem_limite:
        max_paginas = st.number_input("Máx. de páginas a coletar", min_value=1, value=3)

    if st.button("▶️ Rodar pipeline agora", width="stretch"):
        with st.spinner("Coletando e classificando..."):
            params = {"dias": dias}
            if max_paginas is not None:
                params["max_paginas"] = max_paginas
            try:
                resposta = requests.post(f"{API_BASE_URL}/pipeline/executar", params=params, timeout=900)
                resposta.raise_for_status()
                st.success("Pipeline concluído!")
                st.json(resposta.json())
                st.cache_data.clear()
            except requests.exceptions.RequestException as erro:
                st.error(f"Falha ao executar o pipeline: {erro}")

    st.divider()
    limite = st.slider("Quantas contratações carregar", 10, 500, 100, step=10)

try:
    df = carregar_contratacoes(limite)
except requests.exceptions.RequestException:
    st.error(
        f"Não foi possível conectar à API em `{API_BASE_URL}`. "
        "Ela está rodando? (`uvicorn app.api.main:app --reload`)"
    )
    st.stop()

if df.empty:
    st.info("Nenhuma contratação salva ainda. Use a barra lateral para rodar o pipeline.")
    st.stop()

st.caption(f"Dados carregados às {pd.Timestamp.now().strftime('%H:%M:%S')} (cache de {CACHE_TTL_SEGUNDOS}s).")

col_filtro1, col_filtro2 = st.columns(2)
categorias = sorted(df["categoria"].dropna().unique().tolist())
riscos = sorted(df["risco"].dropna().unique().tolist())

categorias_selecionadas = col_filtro1.multiselect(
    "Categoria", categorias, default=categorias, placeholder="Selecione uma ou mais categorias"
)
riscos_selecionados = col_filtro2.multiselect(
    "Nível de risco", riscos, default=riscos, placeholder="Selecione um ou mais níveis"
)

df_filtrado = df[df["categoria"].isin(categorias_selecionadas) & df["risco"].isin(riscos_selecionados)]

st.divider()

# Métricas refletem o filtro aplicado, não o total carregado - senão os
# números não batem com o que está de fato visível na tabela abaixo.
col1, col2, col3, col4 = st.columns(4)
col1.metric("Total filtrado", f"{len(df_filtrado)} / {len(df)}")
col2.metric("Risco alto", int((df_filtrado["risco"] == "HIGH").sum()))
col3.metric("Risco médio", int((df_filtrado["risco"] == "MEDIUM").sum()))
col4.metric("Valor total estimado", f"R$ {df_filtrado['valor_estimado'].fillna(0).sum():,.2f}")

st.divider()

if df_filtrado.empty:
    st.warning("Nenhuma contratação corresponde aos filtros selecionados.")
else:
    st.dataframe(
        df_filtrado.style.map(lambda r: _COR_POR_RISCO.get(r, ""), subset=["risco"]),
        width="stretch",
        hide_index=True,
        column_order=[
            "orgao",
            "objeto_compra",
            "categoria",
            "risco",
            "resumo",
            "valor_estimado",
            "data_publicacao",
            "numero_controle_pncp",
        ],
        column_config={
            "orgao": "Órgão",
            "objeto_compra": "Objeto da compra",
            "categoria": "Categoria",
            "risco": "Risco",
            "resumo": "Resumo (IA)",
            "valor_estimado": st.column_config.NumberColumn("Valor estimado", format="R$ %.2f"),
            "data_publicacao": "Publicado em",
            "numero_controle_pncp": "Nº controle PNCP",
        },
    )

st.caption(f"Mostrando {len(df_filtrado)} de {len(df)} contratações carregadas.")
