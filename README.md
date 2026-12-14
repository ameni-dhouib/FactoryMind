# FactoryMind: Smart-Factory Knowledge Graph (W3C SOSA/SSN) + LLM Text-to-SPARQL Assistant

![tests](https://github.com/ameni-dhouib/factorymind/actions/workflows/tests.yml/badge.svg)
![python](https://img.shields.io/badge/python-3.10%2B-blue)
![license](https://img.shields.io/badge/license-MIT-green)

Maintenance engineers should not have to learn SPARQL to ask
*"Which pump had the most false alarms last week?"*.
This project builds a **semantic knowledge graph** of a small plant (machines, sensors, monitoring runs,
faults, alerts and the rules that explain them) on top of the **W3C SOSA/SSN ontology**. On top of the graph sits an
**assistant that translates plain-English questions into SPARQL**, checks that each query is safe,
runs it, and shows its work.

```mermaid
flowchart LR
    A[PulseGuard<br/>alerts + readable rules] -->|import_alerts.py| B[CSV: runs, alert episodes, rules]
    B -->|build_graph.py| C[(RDF knowledge graph<br/>SOSA/SSN + sf: ontology)]
    Q[Engineer's question] --> T{Translator}
    T -->|Claude, structured JSON output| S[SPARQL]
    T -->|offline regex templates| S
    S --> V[Safety check<br/>SELECT/ASK only, no SERVICE,<br/>row cap]
    V -->|error: send back once| T
    V --> C
    C --> R[Result table] --> N[Answer in plain English<br/>+ query shown]
```

It is the second half of a two-part portfolio:
[**PulseGuard**](https://github.com/ameni-dhouib/pulseguard) detects pump faults
from sensor data and explains them with IF/THEN rules. **This repository** turns those alerts into
connected knowledge that anyone can query in plain language.

| | |
|---|---|
| **Topics** | Semantic web, IoT ontologies (SOSA/SSN), knowledge graphs, generative AI, natural-language interfaces |
| **Stack** | Python, rdflib, SPARQL 1.1, Anthropic Claude API (structured outputs), Streamlit, pytest, GitHub Actions |

## Example

Real output of the offline backend (`make ask-offline`):

```text
> How many alerts did each pump raise?

-- SPARQL --------------------------------------------------
SELECT ?tag (COUNT(?a) AS ?alerts) WHERE {
  ?a a sf:AlertEpisode ; sf:raisedOn ?m . ?m sf:tag ?tag .
} GROUP BY ?tag ORDER BY DESC(?alerts)

-- Result --------------------------------------------------
tag | alerts
P-101 | 69
P-102 | 20
P-202 | 17
P-201 | 15
P-203 | 4
```

With the Claude backend you get the same transparency (the query and the raw rows are always shown) plus a plain-English
answer, and it can handle free-form questions such as *"Which pumps had no false alarm?"*, which
need `FILTER NOT EXISTS`, or *"For each rule, what share of its alerts were real faults?"*.

## The knowledge graph

The ontology [`ontology/smart-factory.ttl`](ontology/smart-factory.ttl) reuses SOSA/SSN wherever it can
(`sosa:Platform`, `sosa:Sensor`, `sosa:hosts`, `sosa:observes`, `sosa:ObservableProperty`) and adds only what condition
monitoring needs:

```
sf:Plant ◄─partOf─ sf:ProductionLine ◄─partOf─ sf:Pump (⊑ sosa:Platform) ─sosa:hosts─► sosa:Sensor ─sosa:observes─► sf:FlowRate, sf:Vibration, ...
                                                  ▲                                                                       ▲
                                    sf:monitors   │   sf:raisedOn                                         sf:involvesProperty│
                          sf:MonitoringRun ◄─sf:duringRun─ sf:AlertEpisode ─sf:explainedBy─► sf:DiagnosticRule ──────────────┘
                                 │ sf:hasFault                  │ sf:isConfirmed (real fault or false alarm)
                                 ▼                              │ sf:durationSeconds, sf:peakScore, sf:startTime ...
                          sf:FaultType (cavitation, rotor imbalance, closed valve, leak ...)
```

| Content | Count | Source |
|---|---|---|
| Pumps / sensors | 5 / 40 | simulated plant layout (2 production lines) |
| Monitoring runs | 33 | real experiments from the [SKAB](https://github.com/waico/SKAB) pump testbed |
| Alert episodes | 125 (71 real faults, 54 false alarms) | produced by the autoencoder in the companion project |
| Diagnostic rules | 3 | extracted by the companion project's decision-tree surrogate |
| Triples | ~1,900 | |

**What is real and what is simulated:** the sensor data, faults, alerts and rules are real outputs from the
SKAB testbed and the companion ML pipeline. SKAB is a single test rig, so to make the graph look like a
plant, each family of experiments is assigned to one of 5 pumps on 2 lines. The mapping is in
[`build_graph.py`](src/factorykg/build_graph.py).

## How the assistant works

1. **Grounding.** The system prompt contains the whole ontology plus the identifiers the model needs
   to write filters (pump tags, fault types, rule ids). This prompt is the same for every question, so it is cached.
2. **Structured output.** Claude must answer with JSON `{answerable, sparql, explanation}` that matches a schema,
   so there is no fragile text parsing. When a question is out of scope, the model sets `answerable: false`
   instead of inventing a query.
3. **Safety.** Generated queries are parsed before they run. Only `SELECT`/`ASK` are allowed (no `INSERT`/`DELETE`),
   `SERVICE` calls to remote endpoints are refused, and results are capped at 200 rows.
4. **Self-correction.** If the query fails to parse or run, the error message is sent back once and the
   model fixes its own query (this is tested in [`tests/test_assistant.py`](tests/test_assistant.py)).
5. **Answer.** A second, low-effort call phrases the result in 1 to 3 sentences, using only the returned rows.

There is also an **offline template backend**: regular expressions mapped to SPARQL, which is how
natural-language interfaces were built before LLMs. It needs no API key and serves as the baseline.

## Evaluation

[`benchmark/questions.json`](benchmark/questions.json) contains 20 engineering questions with hand-written
gold SPARQL, in 6 categories (lookup, aggregation, multi-hop, ranking, negation, yes/no).
The metric is **execution accuracy**: a generated query counts as correct if it returns the same answer as the
gold query (extra helpful columns are allowed).

| Backend | Accuracy | lookup | aggregation | multi-hop | ranking | negation | yes/no |
|---|---|---|---|---|---|---|---|
| Regex templates (offline baseline) | **55 %** (11/20) | 4/5 | 5/8 | 1/4 | 1/1 | 0/1 | 0/1 |
| Claude (`claude-opus-5-5`) | run `make eval` | | | | | | |

The templates handle the questions they were written for and fail on anything else, especially multi-hop questions, negation and
yes/no questions. Closing that gap is the reason to use an LLM. To fill in the Claude row, run `make eval`
(20 questions, a few cents). The per-question results are saved to `reports/eval_claude.json`.

## Run it

```bash
git clone https://github.com/ameni-dhouib/factorymind.git
cd factorymind
python -m venv .venv && source .venv/bin/activate      # Windows: .venv\Scripts\activate
make install

make ask-offline           # chat in the terminal, offline templates (no key needed)
make eval-offline          # benchmark the template baseline
make test                  # unit tests (the Claude path is tested with a fake local API server)

# With Claude:
ant auth login             # browser sign-in, or: export ANTHROPIC_API_KEY=...
make ask                   # terminal chat
make app                   # Streamlit chat UI
make eval                  # benchmark Claude
```

Settings: `FACTORYKG_MODEL` (default `claude-opus-5-5`) and `FACTORYKG_EFFORT` (default `medium`).

To rebuild the alert data from the companion project (optional, because the CSVs are already in `data/`):

```bash
make import-alerts graph   # expects ../pulseguard/data/warehouse.db
```

## Project structure

```
ontology/smart-factory.ttl   the ontology (TBox), extends SOSA/SSN
data/                        runs, alert episodes, rules (CSV) and the generated graph (factory.ttl)
benchmark/questions.json     20 questions with gold SPARQL
src/factorykg/
  import_alerts.py           alarms (per second) -> alert episodes, from the ML project's warehouse
  build_graph.py             CSV -> RDF instances (ABox)
  sparql.py                  safe query execution
  llm.py                     Claude text-to-SPARQL with structured output and self-correction
  baseline.py                offline regex templates
  assistant.py               question -> query -> result -> answer
  evaluate.py                execution-accuracy benchmark
  cli.py                     terminal chat
app/streamlit_app.py         web chat UI
```

## Future work
* Add an OWL reasoner (for example, infer that a pump is "critical" when it has repeated confirmed alerts).
* Stream new alerts into the graph live instead of rebuilding it.
* Compare smaller and cheaper models on the benchmark (accuracy against cost per question).
* Multilingual questions (French and Arabic) for local plant operators.

## License
The code is released under the MIT license. The SKAB data that the alerts are derived from belongs to its authors
(GPL-3.0): Katser, I. D., & Kozitsin, V. O. (2020), *Skoltech Anomaly Benchmark (SKAB)*,
https://doi.org/10.34740/KAGGLE/DSV/1693952.
