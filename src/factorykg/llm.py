"""Text-to-SPARQL with Claude.

The model receives the ontology (the "schema" of the graph) plus a few facts about
the instances (pump tags, fault types, rule ids), and must answer with a JSON object
{"answerable", "sparql", "explanation"}. Structured outputs guarantee the JSON shape.

If the query fails (syntax error or unsafe), the error is sent back once so the model
can correct itself.

Credentials: run `ant auth login` (browser sign-in) or set ANTHROPIC_API_KEY.
"""
from __future__ import annotations

import json
from dataclasses import dataclass

import anthropic
from rdflib import Graph

from . import config as C
from .sparql import PREFIXES

SCHEMA = {
    "type": "object",
    "properties": {
        "answerable": {"type": "boolean",
                       "description": "false if the graph cannot answer the question"},
        "sparql": {"type": "string", "description": "a SPARQL 1.1 SELECT or ASK query"},
        "explanation": {"type": "string",
                        "description": "one sentence explaining how the query answers the question"},
    },
    "required": ["answerable", "sparql", "explanation"],
    "additionalProperties": False,
}

INSTRUCTIONS = """You translate maintenance engineers' questions into SPARQL 1.1 queries
over a smart-factory knowledge graph built on the W3C SOSA/SSN ontology.

Rules:
- Write a single read-only SELECT or ASK query. Never write UPDATE, INSERT, DELETE or SERVICE.
- Use only classes and properties that appear in the ontology below.
- Use these prefixes (they are added automatically if you omit them):
{prefixes}
- Return human-readable values (sf:tag, rdfs:label, numbers) rather than bare URIs.
- A "false alarm" is an sf:AlertEpisode with sf:isConfirmed false.
- Pumps are identified by their sf:tag, e.g. "P-101". Lines are sf:LineA and sf:LineB.
- If the question cannot be answered from this graph, set answerable to false and
  explain why in the explanation field (sparql can then be an empty string).

ONTOLOGY (Turtle):
{ontology}

INSTANCE FACTS:
{facts}
"""


def instance_facts(graph: Graph) -> str:
    """Short list of identifiers that the model needs to write correct filters."""
    q = lambda s: sorted(str(r[0]) for r in graph.query(PREFIXES + s))
    pumps = q("SELECT ?t WHERE { ?m a sf:Pump ; sf:tag ?t }")
    faults = q("SELECT ?f WHERE { ?f a sf:FaultType }")
    rules = q("SELECT ?r WHERE { ?r a sf:DiagnosticRule }")
    props = q("SELECT ?p WHERE { ?p a sosa:ObservableProperty }")
    return "\n".join([
        f"- Pump tags: {', '.join(pumps)}",
        f"- Fault types: {', '.join(f.split('#')[1] for f in faults)}",
        f"- Diagnostic rules: {', '.join(r.split('#')[1] for r in rules)}",
        f"- Observable properties: {', '.join(p.split('#')[1] for p in props)}",
        "- Each pump hosts 8 sensors (sosa:hosts); each sensor sosa:observes one property.",
        "- Times are xsd:dateTime literals from March 2020.",
    ])


@dataclass
class Translation:
    answerable: bool
    sparql: str
    explanation: str


class ClaudeTranslator:
    name = "claude"

    def __init__(self, graph: Graph, model: str = C.CLAUDE_MODEL, effort: str = C.CLAUDE_EFFORT):
        self.client = anthropic.Anthropic()
        self.model, self.effort = model, effort
        ontology = C.ONTOLOGY_FILE.read_text()
        # The system prompt is identical for every question -> cache it.
        self.system = [{
            "type": "text",
            "text": INSTRUCTIONS.format(prefixes=PREFIXES, ontology=ontology,
                                        facts=instance_facts(graph)),
            "cache_control": {"type": "ephemeral"},
        }]
        self.messages: list[dict] = []

    def _call(self) -> Translation:
        response = self.client.beta.messages.create(
            model=self.model,
            max_tokens=16000,
            system=self.system,
            messages=self.messages,
            output_config={"effort": self.effort,
                           "format": {"type": "json_schema", "schema": SCHEMA}},
            # if the model declines for policy reasons, let the API retry on its default fallback
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
        if response.stop_reason == "refusal":
            return Translation(False, "", "The model declined to answer this question.")
        # keep the full content (incl. thinking blocks) for a possible correction turn
        self.messages.append({"role": "assistant", "content": response.content})
        text = next(b.text for b in response.content if b.type == "text")
        data = json.loads(text)
        return Translation(bool(data["answerable"]), data["sparql"], data["explanation"])

    def translate(self, question: str) -> Translation:
        self.messages = [{"role": "user", "content": question}]
        return self._call()

    def correct(self, error: str) -> Translation:
        """Send the execution error back once and ask for a fixed query."""
        self.messages.append({"role": "user", "content":
                              f"Running your query failed with this error:\n{error}\n"
                              "Return a corrected query."})
        return self._call()

    def phrase_answer(self, question: str, records: list[dict], truncated: bool) -> str:
        """Turn the query result into a short natural-language answer."""
        note = " (the result was cut at the row limit)" if truncated else ""
        response = self.client.messages.create(
            model=self.model,
            max_tokens=2000,
            output_config={"effort": "low"},
            system="Answer the maintenance engineer's question in 1-3 plain sentences, "
                   "using only the query results provided. Do not invent data.",
            messages=[{"role": "user", "content":
                       f"Question: {question}\nQuery results{note} "
                       f"({len(records)} rows): {json.dumps(records, default=str)}"}],
        )
        if response.stop_reason == "refusal":
            return ""
        return "".join(b.text for b in response.content if b.type == "text")
