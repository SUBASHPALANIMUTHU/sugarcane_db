# app/streamlit_app.py

import streamlit as st
import sqlite3
import pandas as pd
from utilities import search_motif

import os

DB_PATH = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "sugarcane_db.sqlite"))


st.set_page_config(page_title="Sugarcane Transcriptome DB", layout="wide")
st.title("Sugarcane Multi-Cultivar Transcriptome Database")

# Connect to DB
conn = sqlite3.connect(DB_PATH)

# Sidebar: choose cultivar
cultivar_list = pd.read_sql("SELECT DISTINCT cultivar FROM transcripts", conn)
selected_cultivar = st.sidebar.selectbox("Select Cultivar", cultivar_list['cultivar'].tolist())

# Search by header
search_header = st.sidebar.text_input("Search Header (optional)")

# Motif search
motif_input = st.sidebar.text_input("Search Motif (regex, optional)")

query = f"SELECT * FROM transcripts WHERE cultivar='{selected_cultivar}'"
if search_header:
    query += f" AND header LIKE '%{search_header}%'"

df = pd.read_sql(query, conn)

st.write(f"Showing {len(df)} transcripts for {selected_cultivar}")
st.dataframe(df[['header','gc_content']])

# Motif search
if motif_input:
    df['motif_positions'] = df['sequence'].apply(lambda x: search_motif(x, motif_input))
    st.write("Motif positions found:")
    st.dataframe(df[['header','motif_positions']])

conn.close()
