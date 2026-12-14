"""The assistant: question -> SPARQL -> safe execution -> answer.

Usage from Python:
    from factorykg.assistant import Assistant
    bot = Assistant(backend="claude")        # or "templates" (offline)
    reply = bot.ask("Which pump had the most false alarms?")
    print(reply.answer, reply.sparql, reply.result.rows)
"""
from __future__ import annotations

from dataclasses import dataclass, field

from .baseline import TemplateTranslator
from .build_graph import load_graph
from .sparql import QueryResult, UnsafeQueryError, run


@dataclass
class Reply:
    question: str
    answerable: bool
    sparql: str = ""
    explanation: str = ""
    result: QueryResult = field(default_factory=QueryResult)
    answer: str = ""
    error: str = ""
    attempts: int = 0


def make_translator(backend: str, graph):
    if backend == "templates":
        return TemplateTranslator(graph)
    if backend == "claude":
        from .llm import ClaudeTranslator  # imported lazily: needs credentials
        return ClaudeTranslator(graph)
    raise ValueError(f"unknown backend {backend!r} (use 'claude' or 'templates')")


def fallback_answer(result: QueryResult) -> str:
    """Plain answer when no LLM is used to phrase it."""
    if result.boolean is not None:
        return "Yes." if result.boolean else "No."
    if not result.rows:
        return "No matching data."
    if len(result.rows) == 1 and len(result.columns) == 1:
        return f"{result.columns[0]}: {result.rows[0][0]}"
    return f"{len(result.rows)} rows{' (truncated)' if result.truncated else ''}."


class Assistant:
    def __init__(self, backend: str = "templates", graph=None, max_attempts: int = 2):
        self.graph = graph if graph is not None else load_graph()
        self.translator = make_translator(backend, self.graph)
        self.max_attempts = max_attempts

    def ask(self, question: str, phrase: bool = True) -> Reply:
        t = self.translator.translate(question)
        reply = Reply(question, t.answerable, t.sparql, t.explanation)
        for attempt in range(1, self.max_attempts + 1):
            reply.attempts = attempt
            if not t.answerable:
                reply.answer = t.explanation
                return reply
            try:
                reply.result = run(self.graph, t.sparql)
                reply.error = ""
                break
            except (SyntaxError, UnsafeQueryError, Exception) as exc:  # noqa: B014
                reply.error = str(exc)
                if attempt == self.max_attempts:
                    reply.answer = f"Sorry, I could not build a valid query ({exc})."
                    return reply
                t = self.translator.correct(str(exc))
                reply.answerable, reply.sparql, reply.explanation = t.answerable, t.sparql, t.explanation
        llm_answer = ""
        if phrase:
            llm_answer = self.translator.phrase_answer(
                question, reply.result.as_records(), reply.result.truncated)
        reply.answer = llm_answer or fallback_answer(reply.result)
        return reply
