"""Offline baseline: hand-written question templates (regular expressions -> SPARQL).

This is what a "classic" (pre-LLM) natural-language interface looks like. It needs
no API key, is fully predictable, and is used in CI and as a comparison point:
it answers the question types it was written for and nothing else.
"""
from __future__ import annotations

import re

from .llm import Translation

PUMP = r"(P-?\d{3})"
FAULT_WORDS = {
    "inlet": "ClosedInletValve", "outlet": "ClosedOutletValve", "leak": "FluidLeak",
    "imbalance": "RotorImbalance", "water level": "WaterLevelIncrease",
    "cavitation": "Cavitation", "heating": "FluidHeating", "temperature increase": "FluidHeating",
}
PROPERTY_WORDS = {
    "vibration": "Vibration", "current": "MotorCurrent", "voltage": "MotorVoltage",
    "pressure": "Pressure", "motor temperature": "MotorTemperature",
    "fluid temperature": "FluidTemperature", "flow": "FlowRate",
}


def _pump(q: str) -> str | None:
    m = re.search(PUMP, q, re.IGNORECASE)
    if not m:
        return None
    tag = m.group(1).upper()
    return tag if "-" in tag else f"{tag[0]}-{tag[1:]}"


def _find(words: dict[str, str], q: str) -> str | None:
    return next((v for k, v in words.items() if k in q), None)


def translate(question: str) -> Translation:
    q = question.lower()
    pump = _pump(question)
    pump_filter = f'?m sf:tag "{pump}" .' if pump else ""

    if "false alarm" in q:
        if re.search(r"\b(which|what) pump\b|per pump|by pump|most", q):
            limit = " LIMIT 1" if "most" in q else ""
            return Translation(True, f"""SELECT ?tag (COUNT(?a) AS ?falseAlarms) WHERE {{
  ?a a sf:AlertEpisode ; sf:isConfirmed false ; sf:raisedOn ?m . ?m sf:tag ?tag .
}} GROUP BY ?tag ORDER BY DESC(?falseAlarms){limit}""", "False alarms counted per pump.")
        return Translation(True, f"""SELECT (COUNT(?a) AS ?falseAlarms) WHERE {{
  ?a a sf:AlertEpisode ; sf:isConfirmed false ; sf:raisedOn ?m . {pump_filter}
}}""", "Count of alert episodes that did not overlap a real fault.")

    if "sensor" in q and pump:
        return Translation(True, f"""SELECT ?sensor ?property ?unit WHERE {{
  ?m sf:tag "{pump}" ; sosa:hosts ?s . ?s rdfs:label ?sensor ; sosa:observes ?p ; sf:unit ?unit .
  ?p rdfs:label ?property .
}} ORDER BY ?sensor""", f"Sensors hosted by pump {pump}.")

    if "rule" in q:
        prop = _find(PROPERTY_WORDS, q)
        if prop:
            return Translation(True, f"""SELECT ?rule ?condition WHERE {{
  ?r a sf:DiagnosticRule ; rdfs:label ?rule ; sf:condition ?condition ;
     sf:involvesProperty sf:{prop} .
}} ORDER BY ?rule""", f"Rules that use {prop}.")
        return Translation(True, """SELECT ?rule ?condition (COUNT(?a) AS ?alerts) WHERE {
  ?r a sf:DiagnosticRule ; rdfs:label ?rule ; sf:condition ?condition .
  OPTIONAL { ?a sf:explainedBy ?r }
} GROUP BY ?rule ?condition ORDER BY ?rule""", "All diagnostic rules with their alert counts.")

    if "longest" in q:
        n = int(m.group(1)) if (m := re.search(r"(\d+)\s+longest|longest\s+(\d+)", q)) and m.group(1) \
            else int(m.group(2)) if m else 5
        return Translation(True, f"""SELECT ?alert ?tag ?duration WHERE {{
  ?a a sf:AlertEpisode ; rdfs:label ?alert ; sf:durationSeconds ?duration ; sf:raisedOn ?m .
  ?m sf:tag ?tag . {pump_filter}
}} ORDER BY DESC(?duration) LIMIT {n}""", "Alert episodes sorted by duration.")

    if re.search(r"\b(line|lines)\b", q) and "pump" in q:
        line = "LineA" if re.search(r"line a\b", q) else "LineB" if re.search(r"line b\b", q) else None
        line_filter = f"FILTER(?l = sf:{line})" if line else ""
        return Translation(True, f"""SELECT ?line ?tag WHERE {{
  ?m a sf:Pump ; sf:tag ?tag ; sf:partOf ?l . ?l rdfs:label ?line . {line_filter}
}} ORDER BY ?tag""", "Pumps and their production line.")

    if "fault" in q and pump:
        return Translation(True, f"""SELECT DISTINCT ?fault WHERE {{
  ?run sf:monitors ?m ; sf:hasFault ?f . ?m sf:tag "{pump}" . ?f rdfs:label ?fault .
}}""", f"Faults recorded during runs on {pump}.")

    if "alert" in q and (fault := _find(FAULT_WORDS, q)):
        return Translation(True, f"""SELECT (COUNT(?a) AS ?alerts) WHERE {{
  ?a a sf:AlertEpisode ; sf:duringRun ?run . ?run sf:hasFault sf:{fault} .
}}""", f"Alert episodes raised during runs with fault {fault}.")

    if re.search(r"how many alert|number of alert|count .*alert", q):
        if pump:
            return Translation(True, f"""SELECT (COUNT(?a) AS ?alerts) WHERE {{
  ?a a sf:AlertEpisode ; sf:raisedOn ?m . ?m sf:tag "{pump}" .
}}""", f"Alert episodes on {pump}.")
        if re.search(r"each pump|per pump|by pump", q):
            return Translation(True, """SELECT ?tag (COUNT(?a) AS ?alerts) WHERE {
  ?a a sf:AlertEpisode ; sf:raisedOn ?m . ?m sf:tag ?tag .
} GROUP BY ?tag ORDER BY DESC(?alerts)""", "Alert episodes per pump.")
        return Translation(True, "SELECT (COUNT(?a) AS ?alerts) WHERE { ?a a sf:AlertEpisode }",
                           "Total number of alert episodes.")

    return Translation(False, "", "No template matches this question. "
                       "Use the Claude backend for free-form questions.")


class TemplateTranslator:
    name = "templates"

    def __init__(self, graph=None):
        pass

    def translate(self, question: str) -> Translation:
        return translate(question)

    def correct(self, error: str) -> Translation:
        return Translation(False, "", f"Template query failed: {error}")

    def phrase_answer(self, question, records, truncated) -> str:
        return ""
