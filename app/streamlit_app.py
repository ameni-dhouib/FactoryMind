"""Chat interface for the smart-factory assistant.

Run:  streamlit run app/streamlit_app.py
"""
import os

import pandas as pd
import streamlit as st

from factorykg.assistant import Assistant
from factorykg.sparql import run

st.set_page_config(page_title="FactoryMind", layout="wide")
st.title("FactoryMind: smart factory assistant")
st.caption("Ask questions in plain English. The assistant writes a SPARQL query over a "
           "W3C SOSA/SSN knowledge graph, checks that it is safe, runs it, and shows its work.")

has_credentials = bool(os.environ.get("ANTHROPIC_API_KEY") or os.environ.get("ANTHROPIC_AUTH_TOKEN")
                       or os.path.exists(os.path.expanduser("~/.config/anthropic")))
with st.sidebar:
    backend = st.radio("Backend", ["claude", "templates"], index=0 if has_credentials else 1,
                       help="'templates' works offline but only understands a few question types.")
    if backend == "claude" and not has_credentials:
        st.warning("No Anthropic credentials found. Run `ant auth login` or set ANTHROPIC_API_KEY.")
    st.markdown("**Example questions**")
    examples = [
        "Which pump had the most false alarms?",
        "How many alerts were raised during cavitation runs?",
        "Which pumps had no false alarm?",
        "For each rule, what share of its alerts were real faults?",
        "What is the total alert time in seconds on line B?",
    ]
    for ex in examples:
        if st.button(ex, width="stretch"):
            st.session_state["pending"] = ex


@st.cache_resource
def get_bot(name: str) -> Assistant:
    return Assistant(backend=name)


bot = get_bot(backend)

with st.expander("Plant overview"):
    overview = run(bot.graph, """
        SELECT ?line ?pump (COUNT(DISTINCT ?a) AS ?alerts) WHERE {
          ?m a sf:Pump ; sf:tag ?pump ; sf:partOf ?l . ?l rdfs:label ?line .
          OPTIONAL { ?a sf:raisedOn ?m }
        } GROUP BY ?line ?pump ORDER BY ?pump""")
    st.dataframe(pd.DataFrame(overview.rows, columns=overview.columns), hide_index=True)

if "history" not in st.session_state:
    st.session_state["history"] = []

question = st.chat_input("Ask about pumps, sensors, alerts, faults or rules ...")
question = question or st.session_state.pop("pending", None)
if question:
    with st.spinner("Thinking ..."):
        st.session_state["history"].append(bot.ask(question))

for reply in reversed(st.session_state["history"]):
    with st.chat_message("user"):
        st.write(reply.question)
    with st.chat_message("assistant"):
        st.write(reply.answer)
        if reply.sparql:
            with st.expander(f"SPARQL query ({reply.attempts} attempt(s))", expanded=False):
                st.code(reply.sparql, language="sparql")
                st.caption(reply.explanation)
        if reply.result.rows:
            st.dataframe(pd.DataFrame(reply.result.rows, columns=reply.result.columns),
                         hide_index=True)
