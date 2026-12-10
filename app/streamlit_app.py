"""Interface de démonstration : python -m streamlit run app/streamlit_app.py"""
import os
import sys
from pathlib import Path

import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from txt2sql.llm import AnthropicClient
from txt2sql.pipeline import TextToSQL

st.set_page_config(page_title="Texte vers SQL sur Olist", layout="wide")
st.title("Texte vers SQL sur les données Olist")
st.caption("Question en français → requête DuckDB générée par Claude → garde-fou en lecture seule → résultat.")


@st.cache_resource
def pipeline():
    return TextToSQL.from_path(os.environ.get("TXT2SQL_DB", "data/olist.duckdb"), AnthropicClient(),
                               log_path="logs/questions.jsonl")


with st.sidebar:
    level = st.selectbox("Schéma donné au modèle", ["valeurs", "dictionnaire", "schema"])
    repair = st.checkbox("Corriger après une erreur", value=True)
    st.markdown("Exemples :\n- Quel est le chiffre d'affaires par année ?\n- Quels sont les 5 États avec le plus de "
                "clients ?\n- Quelle part des commandes livrées arrive en retard ?")

q = st.text_input("Votre question", placeholder="Quelles catégories rapportent le plus ?")
if q:
    with st.spinner("Génération et exécution…"):
        a = pipeline().ask(q, level=level, repair=repair)
    if a.abstained:
        st.warning(f"Hors périmètre : {a.reason}")
    else:
        st.code(a.sql or "", language="sql")
        if a.ok:
            if a.text:
                st.success(a.text)
            st.dataframe([dict(zip(a.columns, r)) for r in a.rows], use_container_width=True)
        else:
            st.error(a.reason)
    st.caption(f"{a.attempts} tentative(s) · {a.latency_ms} ms · {a.usage['input_tokens']} jetons en entrée")
