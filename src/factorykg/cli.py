"""Command-line chat with the knowledge graph.

    python -m factorykg.cli                          # interactive, Claude backend
    python -m factorykg.cli --backend templates      # offline
    python -m factorykg.cli "Which pump had the most false alarms?"
"""
from __future__ import annotations

import argparse

from .assistant import Assistant


def show(reply) -> None:
    print(f"\n{reply.answer}")
    if reply.sparql:
        print("\n-- SPARQL " + "-" * 50)
        print(reply.sparql.strip())
    r = reply.result
    if r.columns and r.rows:
        print("\n-- Result " + "-" * 50)
        print(" | ".join(r.columns))
        for row in r.rows[:20]:
            print(" | ".join(str(v) for v in row))
        if len(r.rows) > 20:
            print(f"... ({len(r.rows)} rows)")
    print()


def main() -> None:
    p = argparse.ArgumentParser(description="Ask questions about the smart factory")
    p.add_argument("question", nargs="*")
    p.add_argument("--backend", default="claude", choices=["claude", "templates"])
    args = p.parse_args()
    bot = Assistant(backend=args.backend)
    if args.question:
        show(bot.ask(" ".join(args.question)))
        return
    print("Ask a question about the plant (empty line to quit).")
    while q := input("> ").strip():
        show(bot.ask(q))


if __name__ == "__main__":
    main()
