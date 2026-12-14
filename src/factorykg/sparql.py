"""Safe execution of (possibly LLM-generated) SPARQL.

An LLM must never be trusted blindly. Before running a generated query we:
  1. parse it (syntax errors are caught and can be sent back to the LLM),
  2. accept only read-only SELECT / ASK queries (no UPDATE, no CONSTRUCT),
  3. refuse SERVICE clauses (no calls to remote endpoints),
  4. cap the number of returned rows.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field

from rdflib import Graph
from rdflib.plugins.sparql import prepareQuery
from rdflib.term import Literal

from . import config as C

PREFIXES = """PREFIX sf: <http://example.org/smart-factory#>
PREFIX sosa: <http://www.w3.org/ns/sosa/>
PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#>
PREFIX rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#>
PREFIX xsd: <http://www.w3.org/2001/XMLSchema#>
"""


class UnsafeQueryError(ValueError):
    pass


@dataclass
class QueryResult:
    columns: list[str] = field(default_factory=list)
    rows: list[tuple] = field(default_factory=list)
    truncated: bool = False
    boolean: bool | None = None  # for ASK queries

    def as_records(self) -> list[dict]:
        return [dict(zip(self.columns, r)) for r in self.rows]


def with_prefixes(query: str) -> str:
    """Add the standard prefixes if the query does not declare them itself."""
    missing = [line for line in PREFIXES.splitlines()
               if not re.search(rf"PREFIX\s+{re.escape(line.split()[1])}", query, re.IGNORECASE)]
    return "\n".join(missing) + "\n" + query if missing else query


def check(query: str) -> str:
    query = with_prefixes(query.strip())
    if re.search(r"\bSERVICE\b", query, re.IGNORECASE):
        raise UnsafeQueryError("SERVICE (remote queries) is not allowed")
    try:
        parsed = prepareQuery(query)
    except Exception as exc:  # pyparsing raises several exception types
        raise SyntaxError(f"SPARQL syntax error: {exc}") from exc
    kind = parsed.algebra.name
    if kind not in ("SelectQuery", "AskQuery"):
        raise UnsafeQueryError(f"only SELECT and ASK queries are allowed, got {kind}")
    return query


def _py(value):
    if value is None:
        return None
    if isinstance(value, Literal):
        return value.toPython()
    return str(value)


def run(graph: Graph, query: str, max_rows: int = C.MAX_ROWS) -> QueryResult:
    query = check(query)
    res = graph.query(query)
    if res.type == "ASK":
        return QueryResult(boolean=bool(res.askAnswer))
    columns = [str(v) for v in res.vars]
    rows = []
    for i, row in enumerate(res):
        if i >= max_rows:
            return QueryResult(columns, rows, truncated=True)
        rows.append(tuple(_py(v) for v in row))
    return QueryResult(columns, rows)


def normalise(result: QueryResult) -> object:
    """Order-insensitive, column-name-insensitive form used to compare two results."""
    if result.boolean is not None:
        return result.boolean

    def norm(v):
        if isinstance(v, float):
            return f"{v:.3f}"
        if hasattr(v, "is_integer") and not isinstance(v, bool):
            try:
                return f"{float(v):.3f}"
            except (TypeError, ValueError):
                pass
        return str(v)

    return sorted(tuple(sorted(norm(v) for v in row)) for row in result.rows)
