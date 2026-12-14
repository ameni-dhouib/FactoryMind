"""Benchmark: execution accuracy on 20 engineering questions.

For each question we run the gold SPARQL query and the generated query, then compare
the *results* (not the query text, since many different queries are correct).

A prediction counts as correct when it returns the same number of rows and every gold
row's values are found in one predicted row. This allows extra helpful columns
(e.g. returning the pump tag *and* the count) but not missing or wrong values.

Run:  python -m factorykg.evaluate --backend templates
      python -m factorykg.evaluate --backend claude      (needs credentials)
"""
from __future__ import annotations

import argparse
import json
import time
from collections import Counter

from . import config as C
from .assistant import Assistant
from .sparql import QueryResult, run


def _vals(row) -> Counter:
    out = []
    for v in row:
        try:
            out.append(f"{float(v):.3f}" if not isinstance(v, bool) else str(v))
        except (TypeError, ValueError):
            out.append(str(v))
    return Counter(out)


def same_answer(gold: QueryResult, pred: QueryResult) -> bool:
    if gold.boolean is not None or pred.boolean is not None:
        return gold.boolean == pred.boolean
    if len(gold.rows) != len(pred.rows):
        return False
    remaining = [_vals(r) for r in pred.rows]
    for g in (_vals(r) for r in gold.rows):
        match = next((i for i, p in enumerate(remaining) if not (g - p)), None)
        if match is None:
            return False
        remaining.pop(match)
    return True


def evaluate(backend: str) -> dict:
    bench = json.loads(C.BENCHMARK_FILE.read_text())
    bot = Assistant(backend=backend)
    details, t0 = [], time.time()
    for item in bench:
        gold = run(bot.graph, item["gold"])
        try:
            reply = bot.ask(item["question"], phrase=False)
            ok = reply.answerable and not reply.error and same_answer(gold, reply.result)
            sparql, err = reply.sparql, reply.error
        except Exception as exc:  # network/API errors count as failures
            ok, sparql, err = False, "", str(exc)
        details.append({**item, "correct": bool(ok), "predicted": sparql, "error": err})
        print(f"  [{'OK ' if ok else '-- '}] {item['question']}")
    by_cat: dict[str, list[bool]] = {}
    for d in details:
        by_cat.setdefault(d["category"], []).append(d["correct"])
    summary = {
        "backend": backend,
        "accuracy": sum(d["correct"] for d in details) / len(details),
        "by_category": {k: f"{sum(v)}/{len(v)}" for k, v in sorted(by_cat.items())},
        "seconds": round(time.time() - t0, 1),
    }
    C.REPORTS_DIR.mkdir(exist_ok=True)
    (C.REPORTS_DIR / f"eval_{backend}.json").write_text(
        json.dumps({"summary": summary, "details": details}, indent=2, default=str))
    return summary


def main() -> None:
    p = argparse.ArgumentParser()
    p.add_argument("--backend", default="templates", choices=["templates", "claude"])
    s = evaluate(p.parse_args().backend)
    print(f"\nExecution accuracy ({s['backend']}): {s['accuracy']:.0%}  {s['by_category']}")


if __name__ == "__main__":
    main()
